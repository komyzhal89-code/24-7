import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask, request, jsonify, render_template_string, session, redirect, url_for
import threading
import random
import string
import os
import json
import asyncio
import yt_dlp
from collections import deque
from dotenv import load_dotenv

load_dotenv()

# ================= 설정 =================
TOKEN = os.environ.get("DISCORD_TOKEN")
GUILD_ID = 1326498746933972993  # 서버 ID (필요시 변경)
DATA_FILE = "data.json"

UNVERIFIED_ROLE = "미인증"

# ================= 데이터베이스 관리 =================
def load_data():
    if not os.path.exists(DATA_FILE):
        return {"last_uid": 0, "users": {}, "codes": {}}
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {"last_uid": 0, "users": {}, "codes": {}}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

# ================= 디코 봇 =================
intents = discord.Intents.all()
bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree

# ================= 음악 설정 =================
ytdl_format_options = {
    'format': 'bestaudio/best',
    'outtmpl': '%(extractor)s-%(id)s-%(title)s.%(ext)s',
    'restrictfilenames': True,
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'auto',
    'source_address': '0.0.0.0'
}
ffmpeg_options = {
    'options': '-vn'
}
ytdl = yt_dlp.YoutubeDL(ytdl_format_options)
music_queue = {} # guild_id: deque()

def generate_code():
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))

class TicketButton(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="티켓 열기", style=discord.ButtonStyle.primary, custom_id="open_ticket_btn", emoji="🎫")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        category = discord.utils.get(guild.categories, name="티켓")
        if not category:
            category = await guild.create_category("티켓")

        channel_name = f"티켓-{interaction.user.name}"
        existing_channel = discord.utils.get(guild.channels, name=channel_name)
        if existing_channel:
            return await interaction.response.send_message("❌ 이미 열려있는 티켓이 있습니다.", ephemeral=True)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        
        channel = await guild.create_text_channel(name=channel_name, category=category, overwrites=overwrites)
        
        view = InTicketView()
        embed = discord.Embed(
            title="🎫 티켓 생성 완료", 
            description=f"{interaction.user.mention} 님, 관리자가 곧 확인하겠습니다.\n문의하실 내용을 남겨주세요.\n\n`🔒 티켓 닫기` - 티켓을 종료합니다.\n`🙋 담당하기` - 관리자가 이 티켓을 맡습니다.\n`📄 대화 기록` - 텍스트 기록을 추출합니다.",
            color=discord.Color.blue()
        )
        await channel.send(content=interaction.user.mention, embed=embed, view=view)
        await interaction.response.send_message(f"✅ 티켓이 생성되었습니다: {channel.mention}", ephemeral=True)

class InTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="티켓 닫기", style=discord.ButtonStyle.danger, custom_id="close_ticket", emoji="🔒")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("이 티켓은 5초 뒤에 삭제됩니다...")
        await asyncio.sleep(5)
        await interaction.channel.delete()

    @discord.ui.button(label="담당하기", style=discord.ButtonStyle.success, custom_id="claim_ticket", emoji="🙋")
    async def claim_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("❌ 관리자만 티켓을 담당할 수 있습니다.", ephemeral=True)
            
        embed = discord.Embed(title="✅ 담당자 배정", description=f"이 티켓은 이제 {interaction.user.mention} 님이 담당합니다.", color=discord.Color.green())
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.channel.send(embed=embed)

    @discord.ui.button(label="대화 기록", style=discord.ButtonStyle.secondary, custom_id="transcript_ticket", emoji="📄")
    async def transcript_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        messages = [msg async for msg in interaction.channel.history(limit=100, oldest_first=True)]
        
        transcript = f"--- 티켓 기록 ({interaction.channel.name}) ---\n\n"
        for msg in messages:
            transcript += f"[{msg.created_at.strftime('%Y-%m-%d %H:%M:%S')}] {msg.author.name}: {msg.clean_content}\n"
            
        with open("transcript.txt", "w", encoding="utf-8") as f:
            f.write(transcript)
            
        await interaction.channel.send("📄 대화 기록이 생성되었습니다.", file=discord.File("transcript.txt"))

@bot.event
async def on_ready():
    bot.add_view(TicketButton())
    bot.add_view(InTicketView())
    await tree.sync()
    print(f"{bot.user} 고유번호 봇 실행 완료!")

# 🔑 /인증
@tree.command(name="인증", description="로블록스 연동 인증 코드를 개인 DM으로 발급받습니다.")
async def 인증(interaction: discord.Interaction):
    data = load_data()
    user_id_str = str(interaction.user.id)

    if user_id_str in data["users"]:
        return await interaction.response.send_message("❌ 이미 인증된 계정입니다.", ephemeral=True)

    # 기존 코드 확인 (재시도 시 덮어쓰기)
    code = generate_code()
    data["codes"][code] = user_id_str
    save_data(data)

    try:
        # 개인 DM으로 전송
        await interaction.user.send(
            f"✅ **인증 안내**\n"
            f"로블록스 인증 센터(https://www.roblox.com/ko/games/131467007908121/DBS) 에 접속하여 아래 코드를 입력해주세요:\n\n"
            f"🔑 **인증 코드:** `{code}`"
        )
        await interaction.response.send_message("✅ 개인 DM으로 인증 코드를 성공적으로 전송했습니다! DM을 확인해주세요.", ephemeral=True)
    except discord.Forbidden:
        # DM이 막혀있는 경우
        await interaction.response.send_message("❌ DM을 보낼 수 없습니다. 서버 개인정보 보호 설정에서 '서버 멤버가 보내는 다이렉트 메시지 허용'을 켜주세요.", ephemeral=True)

# 🛠️ /고유번호변경 (관리자 전용)
@tree.command(name="고유번호변경", description="[관리자] 특정 유저의 고유번호를 다른 번호로 강제 변경합니다.")
@app_commands.describe(member="변경할 대상", new_uid="새로운 고유번호 (숫자)")
@app_commands.default_permissions(administrator=True)
async def 고유번호변경(interaction: discord.Interaction, member: discord.Member, new_uid: int):
    data = load_data()
    user_id_str = str(member.id)

    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)

    # 고유번호 중복 체크
    for uid, info in data["users"].items():
        if info["uid"] == new_uid:
            return await interaction.response.send_message(f"❌ 이미 다른 유저가 사용 중인 고유번호입니다 ({new_uid}).", ephemeral=True)

    # 변경 진행
    data["users"][user_id_str]["uid"] = new_uid
    save_data(data)

    # 닉네임 업데이트
    info = data["users"][user_id_str]
    nickname = f"{info['uid']}ㆍ{info['job']}ㆍ{info['roblox']}"
    try:
        await member.edit(nick=nickname)
    except Exception as e:
        return await interaction.response.send_message(f"✅ 데이터는 저장되었으나 권한 문제로 닉네임을 변경하지 못했습니다.\n(봇 권한보다 높은 역할이거나 서버 소유자입니다.)", ephemeral=True)

    await interaction.response.send_message(f"✅ {member.mention} 님의 고유번호가 **{new_uid}** (으)로 변경되었습니다.", ephemeral=True)

# 🗑️ /고유번호삭제 (관리자 전용)
@tree.command(name="고유번호삭제", description="[관리자] 특정 유저의 고유번호 및 인증 정보를 초기화합니다.")
@app_commands.describe(member="삭제할 대상")
@app_commands.default_permissions(administrator=True)
async def 고유번호삭제(interaction: discord.Interaction, member: discord.Member):
    data = load_data()
    user_id_str = str(member.id)

    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저이거나 이미 삭제된 유저입니다.", ephemeral=True)

    # 데이터 삭제
    del data["users"][user_id_str]
    save_data(data)

    # 초기화 진행 (닉네임 초기화 처리, 역할 관리 등)
    try:
        await member.edit(nick=None) # 닉네임 초기화
    except discord.Forbidden:
        pass # 권한 없는경우 무시

    # 미인증 역할이 있으면 다시 부여
    guild = member.guild
    unverified = discord.utils.get(guild.roles, name=UNVERIFIED_ROLE)
    if unverified:
        try:
            await member.add_roles(unverified)
        except:
            pass

    await interaction.response.send_message(f"✅ {member.mention} 님의 고유번호 및 인증 정보가 성공적으로 초기화/삭제 되었습니다.", ephemeral=True)

@tree.command(name="강제연동", description="[관리자] 유저를 강제로 로블록스와 연동시킵니다.")
@app_commands.describe(member="연동할 유저", roblox="로블록스 닉네임")
@app_commands.default_permissions(administrator=True)
async def 강제연동(interaction: discord.Interaction, member: discord.Member, roblox: str):
    data = load_data()
    user_id_str = str(member.id)
    
    if user_id_str in data["users"]:
        return await interaction.response.send_message("❌ 이미 연동된 유저입니다. `/연동수정`을 사용하세요.", ephemeral=True)
        
    data["last_uid"] += 1
    new_uid = data["last_uid"]
    
    data["users"][user_id_str] = {
        "uid": new_uid,
        "job": "승객",
        "roblox": roblox,
        "money": 0,
        "status": "퇴근"
    }
    save_data(data)
    
    nickname = f"{new_uid}ㆍ승객ㆍ{roblox}"
    try:
        await member.edit(nick=nickname)
        unverified = discord.utils.get(member.guild.roles, name=UNVERIFIED_ROLE)
        if unverified and unverified in member.roles:
            await member.remove_roles(unverified)
    except:
        pass
        
    await interaction.response.send_message(f"✅ {member.mention} 님이 `{roblox}` 계정으로 강제 연동되었습니다. (UID: {new_uid})")

@tree.command(name="연동수정", description="[관리자] 연동된 유저의 로블록스 닉네임을 수정합니다.")
@app_commands.describe(member="수정할 유저", new_roblox="새로운 로블록스 닉네임")
@app_commands.default_permissions(administrator=True)
async def 연동수정(interaction: discord.Interaction, member: discord.Member, new_roblox: str):
    data = load_data()
    user_id_str = str(member.id)
    
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 연동되지 않은 유저입니다.", ephemeral=True)
        
    data["users"][user_id_str]["roblox"] = new_roblox
    save_data(data)
    
    info = data["users"][user_id_str]
    nickname = f"{info['uid']}ㆍ{info['job']}ㆍ{new_roblox}"
    try:
        await member.edit(nick=nickname)
    except:
        pass
        
    await interaction.response.send_message(f"✅ {member.mention} 님의 로블록스 닉네임이 `{new_roblox}`(으)로 수정되었습니다.")

@tree.command(name="언어설정", description="[관리자] 봇의 기본 언어를 설정합니다.")
@app_commands.describe(lang="언어 선택")
@app_commands.choices(lang=[
    app_commands.Choice(name="한국어", value="한국어"),
    app_commands.Choice(name="English", value="English")
])
@app_commands.default_permissions(administrator=True)
async def 언어설정(interaction: discord.Interaction, lang: app_commands.Choice[str]):
    data = load_data()
    if "guilds" not in data:
        data["guilds"] = {}
    guild_id_str = str(interaction.guild.id)
    if guild_id_str not in data["guilds"]:
        data["guilds"][guild_id_str] = {}
    data["guilds"][guild_id_str]["language"] = lang.value
    save_data(data)
    
    if lang.value == "English":
        await interaction.response.send_message("✅ Bot language has been set to **English**.")
    else:
        await interaction.response.send_message("✅ 봇 언어가 **한국어**로 설정되었습니다.")

@tree.command(name="티켓시스템", description="[관리자] 티켓 생성 버튼을 배치합니다.")
@app_commands.default_permissions(administrator=True)
async def 티켓시스템(interaction: discord.Interaction):
    embed = discord.Embed(
        title="📩 문의 티켓", 
        description="관리자에게 문의가 필요하신 경우 아래 버튼을 눌러 티켓을 생성해주세요.\nIf you need help, please click the button below.", 
        color=discord.Color.green()
    )
    await interaction.channel.send(embed=embed, view=TicketButton())
    await interaction.response.send_message("✅ 티켓 패널이 생성되었습니다.", ephemeral=True)

@tree.command(name="웹계정생성", description="[관리자] 웹 패널에 접속할 수 있는 계정을 생성합니다.")
@app_commands.describe(username="아이디", password="비밀번호", account_type="계정 유형")
@app_commands.choices(account_type=[
    app_commands.Choice(name="영구 (Permanent)", value="영구"),
    app_commands.Choice(name="임시 (24시간)", value="임시")
])
@app_commands.default_permissions(administrator=True)
async def 웹계정생성(interaction: discord.Interaction, username: str, password: str, account_type: app_commands.Choice[str]):
    data = load_data()
    if "web_accounts" not in data:
        data["web_accounts"] = {}
        
    import time
    expires_at = time.time() + 86400 if account_type.value == "임시" else None
    
    data["web_accounts"][username] = {
        "password": password,
        "type": account_type.value,
        "expires_at": expires_at
    }
    save_data(data)
    
    embed = discord.Embed(title="🌐 웹 패널 계정 생성 완료", color=discord.Color.green())
    embed.add_field(name="아이디", value=username, inline=True)
    embed.add_field(name="비밀번호", value=password, inline=True)
    embed.add_field(name="유형", value=account_type.value, inline=True)
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ================= 🎵 노래 명령어 =================
class YTDLSource(discord.PCMVolumeTransformer):
    def __init__(self, source, *, data, volume=0.5):
        super().__init__(source, volume)
        self.data = data
        self.title = data.get('title')
        self.url = data.get('url')

    @classmethod
    async def from_url(cls, url, *, loop=None, stream=False):
        loop = loop or asyncio.get_event_loop()
        data = await loop.run_in_executor(None, lambda: ytdl.extract_info(url, download=not stream))

        if 'entries' in data:
            data = data['entries'][0]

        filename = data['url'] if stream else ytdl.prepare_filename(data)
        return cls(discord.FFmpegPCMAudio(filename, **ffmpeg_options), data=data)

@tree.command(name="재생", description="유튜브 음악을 재생합니다.")
@app_commands.describe(search="검색어 또는 유튜브 링크")
async def 재생(interaction: discord.Interaction, search: str):
    await interaction.response.defer()
    
    if not interaction.user.voice:
        return await interaction.followup.send("❌ 음성 채널에 먼저 접속해주세요.")
        
    voice_channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if not voice_client:
        try:
            voice_client = await voice_channel.connect()
        except Exception as e:
            return await interaction.followup.send(f"❌ 음성 채널 연결 오류: {e}")
    elif voice_client.channel != voice_channel:
        return await interaction.followup.send("❌ 봇이 이미 다른 음성 채널에 있습니다.")

    try:
        player = await YTDLSource.from_url(search, loop=bot.loop, stream=True)
        
        if interaction.guild.id not in music_queue:
            music_queue[interaction.guild.id] = deque()
            
        if voice_client.is_playing():
            music_queue[interaction.guild.id].append(player)
            await interaction.followup.send(f"🎶 대기열에 추가됨: **{player.title}**")
        else:
            voice_client.play(player, after=lambda e: play_next(interaction.guild.id, voice_client))
            await interaction.followup.send(f"▶️ 재생 시작: **{player.title}**")
    except Exception as e:
        await interaction.followup.send(f"❌ 음악 재생 오류 (ffmpeg가 설치되어 있어야 합니다): {e}")

def play_next(guild_id, voice_client):
    if guild_id in music_queue and music_queue[guild_id]:
        player = music_queue[guild_id].popleft()
        voice_client.play(player, after=lambda e: play_next(guild_id, voice_client))

@tree.command(name="정지", description="음악 재생을 멈추고 봇을 내보냅니다.")
async def 정지(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client:
        await voice_client.disconnect()
        if interaction.guild.id in music_queue:
            music_queue[interaction.guild.id].clear()
        await interaction.response.send_message("⏹️ 음악을 정지하고 음성 채널에서 나갔습니다.")
    else:
        await interaction.response.send_message("❌ 봇이 음성 채널에 있지 않습니다.")

@tree.command(name="스킵", description="현재 재생중인 음악을 넘깁니다.")
async def 스킵(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client
    if voice_client and voice_client.is_playing():
        voice_client.stop()
        await interaction.response.send_message("⏭️ 음악을 스킵했습니다.")
    else:
        await interaction.response.send_message("❌ 재생 중인 음악이 없습니다.")

@tree.command(name="대기열", description="현재 음악 대기열을 확인합니다.")
async def 대기열(interaction: discord.Interaction):
    guild_id = interaction.guild.id
    if guild_id not in music_queue or not music_queue[guild_id]:
        return await interaction.response.send_message("🎧 현재 대기열이 비어 있습니다.")
        
    queue_list = list(music_queue[guild_id])
    description = ""
    for i, player in enumerate(queue_list, 1):
        description += f"{i}. **{player.title}**\n"
        
    embed = discord.Embed(title="🎶 음악 대기열", description=description, color=discord.Color.blurple())
    await interaction.response.send_message(embed=embed)

@tree.command(name="볼륨", description="음악 볼륨을 조절합니다 (0-100).")
@app_commands.describe(volume="볼륨 크기")
async def 볼륨(interaction: discord.Interaction, volume: int):
    if volume < 0 or volume > 100:
        return await interaction.response.send_message("❌ 볼륨은 0에서 100 사이로 설정해주세요.", ephemeral=True)
        
    voice_client = interaction.guild.voice_client
    if not voice_client or not voice_client.is_playing():
        return await interaction.response.send_message("❌ 현재 재생 중인 음악이 없습니다.")
        
    # YTDLSource의 volume 수정
    voice_client.source.volume = volume / 100.0
    await interaction.response.send_message(f"🔊 볼륨을 **{volume}%**로 설정했습니다.")

# ================= 🎭 RP (역할극) 명령어 =================
@tree.command(name="내정보", description="나의 캐릭터 정보를 확인합니다.")
async def 내정보(interaction: discord.Interaction):
    data = load_data()
    user_id_str = str(interaction.user.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 아직 인증되지 않은 유저입니다. `/인증`을 먼저 진행해주세요.", ephemeral=True)
    
    info = data["users"][user_id_str]
    money = info.get("money", 0)
    status = info.get("status", "퇴근")
    
    embed = discord.Embed(title=f"👤 {interaction.user.display_name} 님의 정보", color=discord.Color.blue())
    embed.add_field(name="고유번호", value=info['uid'], inline=True)
    embed.add_field(name="직업", value=info['job'], inline=True)
    embed.add_field(name="로블록스", value=info['roblox'], inline=True)
    embed.add_field(name="보유 잔액", value=f"{money:,}원", inline=True)
    embed.add_field(name="출퇴근 상태", value=status, inline=True)
    
    await interaction.response.send_message(embed=embed)

@tree.command(name="유저정보", description="다른 사람의 캐릭터 정보를 확인합니다.")
@app_commands.describe(member="확인할 대상")
async def 유저정보(interaction: discord.Interaction, member: discord.Member):
    data = load_data()
    user_id_str = str(member.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 해당 유저는 아직 인증되지 않았습니다.", ephemeral=True)
    
    info = data["users"][user_id_str]
    money = info.get("money", 0)
    status = info.get("status", "퇴근")
    
    embed = discord.Embed(title=f"👤 {member.display_name} 님의 정보", color=discord.Color.green())
    embed.add_field(name="고유번호", value=info['uid'], inline=True)
    embed.add_field(name="직업", value=info['job'], inline=True)
    embed.add_field(name="로블록스", value=info['roblox'], inline=True)
    embed.add_field(name="출퇴근 상태", value=status, inline=True)
    
    await interaction.response.send_message(embed=embed)

@tree.command(name="직업설정", description="[관리자] 특정 유저의 직업을 변경합니다.")
@app_commands.describe(member="변경할 대상", job="새로운 직업")
@app_commands.default_permissions(administrator=True)
async def 직업설정(interaction: discord.Interaction, member: discord.Member, job: str):
    data = load_data()
    user_id_str = str(member.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    data["users"][user_id_str]["job"] = job
    save_data(data)
    
    info = data["users"][user_id_str]
    nickname = f"{info['uid']}ㆍ{job}ㆍ{info['roblox']}"
    try:
        await member.edit(nick=nickname)
    except:
        pass
    
    await interaction.response.send_message(f"✅ {member.mention} 님의 직업이 **{job}**(으)로 변경되었습니다.")

@tree.command(name="돈지급", description="[관리자] 유저에게 돈을 지급합니다.")
@app_commands.describe(member="지급할 대상", amount="지급할 금액")
@app_commands.default_permissions(administrator=True)
async def 돈지급(interaction: discord.Interaction, member: discord.Member, amount: int):
    data = load_data()
    user_id_str = str(member.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    current_money = data["users"][user_id_str].get("money", 0)
    data["users"][user_id_str]["money"] = current_money + amount
    save_data(data)
    
    await interaction.response.send_message(f"💰 {member.mention} 님에게 **{amount:,}원**을 지급했습니다. (현재 잔액: {data['users'][user_id_str]['money']:,}원)")

@tree.command(name="돈차감", description="[관리자] 유저의 돈을 차감합니다.")
@app_commands.describe(member="차감할 대상", amount="차감할 금액")
@app_commands.default_permissions(administrator=True)
async def 돈차감(interaction: discord.Interaction, member: discord.Member, amount: int):
    data = load_data()
    user_id_str = str(member.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    current_money = data["users"][user_id_str].get("money", 0)
    data["users"][user_id_str]["money"] = max(0, current_money - amount)
    save_data(data)
    
    await interaction.response.send_message(f"💸 {member.mention} 님의 돈을 **{amount:,}원** 차감했습니다. (현재 잔액: {data['users'][user_id_str]['money']:,}원)")

@tree.command(name="출퇴근", description="자신의 출퇴근 상태를 변경합니다.")
@app_commands.describe(status="변경할 상태 (출근/퇴근/휴식)")
@app_commands.choices(status=[
    app_commands.Choice(name="출근", value="출근"),
    app_commands.Choice(name="퇴근", value="퇴근"),
    app_commands.Choice(name="휴식", value="휴식")
])
async def 출퇴근(interaction: discord.Interaction, status: app_commands.Choice[str]):
    data = load_data()
    user_id_str = str(interaction.user.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    data["users"][user_id_str]["status"] = status.value
    save_data(data)
    
    await interaction.response.send_message(f"🏢 {interaction.user.mention} 님의 상태가 **{status.value}**(으)로 변경되었습니다.")

@tree.command(name="무전", description="전체 무전을 보냅니다.")
@app_commands.describe(message="무전 내용")
async def 무전(interaction: discord.Interaction, message: str):
    data = load_data()
    user_id_str = str(interaction.user.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    info = data["users"][user_id_str]
    job = info.get("job", "시민")
    
    embed = discord.Embed(title="📻 무전 수신", description=message, color=discord.Color.dark_grey())
    embed.set_author(name=f"[{job}] {info['roblox']} ({info['uid']})")
    
    await interaction.response.send_message(embed=embed)

@tree.command(name="수배", description="[경찰 전용] 특정 유저를 수배합니다.")
@app_commands.describe(member="수배할 대상", reason="수배 사유")
async def 수배(interaction: discord.Interaction, member: discord.Member, reason: str):
    data = load_data()
    user_id_str = str(interaction.user.id)
    if user_id_str not in data["users"]:
        return await interaction.response.send_message("❌ 인증되지 않은 유저입니다.", ephemeral=True)
        
    caller_job = data["users"][user_id_str].get("job", "")
    if "경찰" not in caller_job:
        return await interaction.response.send_message("❌ 경찰 직업군만 사용할 수 있습니다.", ephemeral=True)
        
    embed = discord.Embed(title="🚨 공개 수배", color=discord.Color.red())
    embed.add_field(name="수배자", value=member.mention, inline=False)
    embed.add_field(name="사유", value=reason, inline=False)
    embed.add_field(name="수배관", value=interaction.user.mention, inline=False)
    
    await interaction.response.send_message("@everyone", embed=embed)

# ================= 24시간 가동 & 로블록스 통신용 서버 =================

app = Flask(__name__)
app.secret_key = os.urandom(24)

WEB_LOGIN_HTML = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>웹 패널 로그인</title>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #1e1e2e; color: #cdd6f4; text-align: center; padding: 100px; }
        .box { background-color: #313244; padding: 40px; border-radius: 10px; display: inline-block; box-shadow: 0 4px 6px rgba(0,0,0,0.3); }
        h2 { color: #89b4fa; margin-bottom: 20px; }
        input { margin: 10px; padding: 12px; width: 250px; border-radius: 5px; border: none; background-color: #1e1e2e; color: #cdd6f4; }
        button { padding: 12px 24px; background-color: #89b4fa; color: #1e1e2e; border: none; border-radius: 5px; font-weight: bold; cursor: pointer; margin-top: 10px; width: 274px; }
        button:hover { background-color: #74c7ec; }
    </style>
</head>
<body>
    <div class="box">
        <h2>🚀 관리자 패널 로그인</h2>
        {% if error %}<p style="color:#f38ba8;">{{ error }}</p>{% endif %}
        <form method="POST">
            <input type="text" name="username" placeholder="아이디" required><br>
            <input type="password" name="password" placeholder="비밀번호" required><br>
            <button type="submit">로그인</button>
        </form>
    </div>
</body>
</html>
"""

WEB_PANEL_HTML = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>서버 관리 웹 패널</title>
    <style>
        body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #1e1e2e; color: #cdd6f4; text-align: center; padding: 50px; }
        h1 { color: #89b4fa; }
        .box { background-color: #313244; padding: 20px; border-radius: 10px; display: inline-block; box-shadow: 0 4px 6px rgba(0,0,0,0.3); margin: 10px; width: 200px; }
        .stat { font-size: 24px; font-weight: bold; color: #a6e3a1; }
        .btn { display: inline-block; padding: 10px 20px; background-color: #89b4fa; color: #1e1e2e; text-decoration: none; border-radius: 5px; font-weight: bold; margin-top: 20px; margin-right: 10px; }
        .btn:hover { background-color: #74c7ec; }
        .btn-danger { background-color: #f38ba8; }
        .btn-danger:hover { background-color: #eba0ac; }
        .user-info { margin-bottom: 30px; font-size: 18px; }
    </style>
</head>
<body>
    <h1>🚀 봇 관리 웹 패널</h1>
    <div class="user-info">안녕하세요, <strong>{{ username }}</strong>님!</div>
    
    <div class="box">
        <h3>등록된 유저 수</h3>
        <p class="stat">{{ user_count }}명</p>
    </div>
    <div class="box">
        <h3>마지막 발급 UID</h3>
        <p class="stat">{{ last_uid }}</p>
    </div>
    <div class="box">
        <h3>봇 상태</h3>
        <p class="stat" style="color: #f38ba8;">온라인 🟢</p>
    </div>
    <br>
    <a href="/" class="btn">새로고침</a>
    <a href="/logout" class="btn btn-danger">로그아웃</a>
</body>
</html>
"""

@app.route("/")
def home():
    if "logged_in" not in session:
        return redirect(url_for("login"))
        
    data = load_data()
    return render_template_string(WEB_PANEL_HTML, user_count=len(data.get("users", {})), last_uid=data.get("last_uid", 0), username=session.get("username", "Admin"))

@app.route("/login", methods=["GET", "POST"])
def login():
    import time
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")
        data = load_data()
        
        accounts = data.get("web_accounts", {})
        if username in accounts:
            acc = accounts[username]
            
            # 기간 만료 체크
            if acc.get("type") == "임시" and acc.get("expires_at"):
                if time.time() > acc["expires_at"]:
                    del data["web_accounts"][username]
                    save_data(data)
                    return render_template_string(WEB_LOGIN_HTML, error="임시 계정의 기간이 만료되었습니다.")
            
            # 비밀번호 확인
            if acc["password"] == password:
                session["logged_in"] = True
                session["username"] = username
                return redirect(url_for("home"))
                
        return render_template_string(WEB_LOGIN_HTML, error="아이디 또는 비밀번호가 올바르지 않습니다.")
    return render_template_string(WEB_LOGIN_HTML)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/api/status")
def api_status():
    return jsonify({"status": "Bot Auth Server Running! (24시간 봇 가동 중)"})

@app.route("/verify", methods=["POST"])
def verify():
    try:
        req_data = request.json
        code = req_data.get("code")
        roblox_name = req_data.get("roblox")

        data = load_data()

        if code in data["codes"]:
            user_id = data["codes"][code]
            
            # 발급할 순차적 고유번호
            data["last_uid"] += 1
            new_uid = data["last_uid"]

            # 유저 데이터 저장
            data["users"][user_id] = {
                "uid": new_uid,
                "job": "승객", # 기본 직업
                "roblox": roblox_name,
                "money": 0,
                "status": "퇴근"
            }
            
            # 사용한 코드 완전 식별/소모 (보안)
            del data["codes"][code]
            save_data(data)

            # 비동기로 디스코드 처리 (닉네임 및 역할 갱신)
            async def process():
                guild = bot.get_guild(GUILD_ID)
                if not guild:
                    return

                member = guild.get_member(int(user_id))
                if not member:
                    return

                # 고유번호ㆍ직업ㆍ로블록스닉네임 형식
                nickname = f"{new_uid}ㆍ승객ㆍ{roblox_name}"

                try:
                    await member.edit(nick=nickname)
                    
                    # 미인증 역할 제거
                    unverified = discord.utils.get(guild.roles, name=UNVERIFIED_ROLE)
                    if unverified and unverified in member.roles:
                        await member.remove_roles(unverified)
                except Exception as e:
                    print("디코 속성 변경 오류:", e)

            bot.loop.create_task(process())

            return jsonify({"status": "success", "uid": new_uid, "job": "승객"})

        return jsonify({"status": "fail", "message": "Invalid code"})

    except Exception as e:
        print("서버 오류:", e)
        return jsonify({"status": "error", "message": str(e)})

# ================= 24시간 봇 가동 (Keep Alive) 및 봇 실행 =================
def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def keep_alive():
    server = threading.Thread(target=run_flask)
    server.start()

# 24시간 가동 서버 시작
keep_alive()

# 봇 실행 (환경 변수에 설정된 TOKEN 사용)
if TOKEN:
    bot.run(TOKEN)
else:
    print("❌ 환경 변수(DISCORD_TOKEN)가 설정되지 않았습니다!")