
import discord
from discord.ext import commands
import sqlite3
import os
import time
import random
import threading
from datetime import timedelta
from collections import defaultdict, deque
from flask import Flask

# =========================
# SKELM CONFIGURATION
# =========================

TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = "+"

AUTO_ROLE_ID = 1583478536478527691

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_FOLDER = os.path.join(BASE_DIR, "images")
DATABASE_PATH = os.path.join(BASE_DIR, "skelm.db")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True

bot = commands.Bot(
    command_prefix=PREFIX,
    intents=intents,
    help_command=None
)

spam_tracker = defaultdict(deque)

# =========================
# DATABASE
# =========================

db = sqlite3.connect(DATABASE_PATH, timeout=30)
cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS settings (
    guild_id INTEGER,
    name TEXT,
    value TEXT,
    PRIMARY KEY (guild_id, name)
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER,
    user_id INTEGER,
    moderator_id INTEGER,
    reason TEXT
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS blacklist (
    user_id INTEGER PRIMARY KEY
)
""")

db.commit()


def get_setting(guild_id, name):
    cursor.execute(
        "SELECT value FROM settings WHERE guild_id=? AND name=?",
        (guild_id, name)
    )
    result = cursor.fetchone()
    return result[0] if result else None


def set_setting(guild_id, name, value):
    cursor.execute("""
        INSERT OR REPLACE INTO settings
        (guild_id, name, value)
        VALUES (?, ?, ?)
    """, (guild_id, name, str(value)))
    db.commit()


def is_blacklisted(user_id):
    cursor.execute(
        "SELECT user_id FROM blacklist WHERE user_id=?",
        (user_id,)
    )
    return cursor.fetchone() is not None


# =========================
# LOGGING
# =========================

async def send_log(guild, message):
    channel_id = get_setting(guild.id, "logs")

    if not channel_id:
        return

    channel = guild.get_channel(int(channel_id))

    if channel:
        try:
            await channel.send(message)
        except discord.HTTPException:
            pass


# =========================
# EVENTS
# =========================

@bot.event
async def on_ready():
    print("=========================")
    print(f"SKELM is online: {bot.user}")
    print(f"Prefix: {PREFIX}")
    print(f"Servers: {len(bot.guilds)}")
    print("=========================")


@bot.event
async def on_message(message):

    if message.author.bot:
        return

    if is_blacklisted(message.author.id):
        return

    if message.guild:

        # ANTI-INVITE

        anti_invite = get_setting(
            message.guild.id,
            "antiinvite"
        )

        if anti_invite == "on":
            content = message.content.lower()

            if (
                "discord.gg/" in content
                or "discord.com/invite/" in content
            ):
                if not message.author.guild_permissions.manage_messages:
                    try:
                        await message.delete()
                        await message.channel.send(
                            f"{message.author.mention}, invitations are not allowed.",
                            delete_after=5
                        )
                    except discord.HTTPException:
                        pass

                    return

        # ANTI-SPAM

        now = time.time()
        key = (message.guild.id, message.author.id)

        tracker = spam_tracker[key]
        tracker.append(now)

        while tracker and now - tracker[0] > 5:
            tracker.popleft()

        if len(tracker) >= 6:
            try:
                await message.delete()

                await message.author.timeout(
                    timedelta(seconds=30),
                    reason="SKELM anti-spam"
                )

                await send_log(
                    message.guild,
                    f"{message.author} was timed out for spamming."
                )

            except discord.HTTPException:
                pass

            tracker.clear()
            return

    await bot.process_commands(message)


@bot.event
async def on_message_delete(message):

    if message.guild and message.author and not message.author.bot:
        await send_log(
            message.guild,
            f"A message by {message.author} was deleted in {message.channel.mention}."
        )


@bot.event
async def on_message_edit(before, after):

    if (
        before.guild
        and not before.author.bot
        and before.content != after.content
    ):
        await send_log(
            before.guild,
            f"A message by {before.author} was edited in {before.channel.mention}."
        )


@bot.event
async def on_member_join(member):

    # AUTOMATIC ROLE

    role = member.guild.get_role(AUTO_ROLE_ID)

    if role:
        try:
            await member.add_roles(
                role,
                reason="SKELM automatic member role"
            )
        except discord.HTTPException as error:
            print(f"Could not assign role to {member}: {error}")

    # WELCOME MESSAGE

    channel_id = get_setting(member.guild.id, "welcome")

    if channel_id:
        channel = member.guild.get_channel(int(channel_id))

        if channel:
            try:
                await channel.send(
                    f"Welcome {member.mention} to **{member.guild.name}**!"
                )
            except discord.HTTPException:
                pass

    await send_log(
        member.guild,
        f"{member} joined the server."
    )


@bot.event
async def on_member_remove(member):

    await send_log(
        member.guild,
        f"{member} left the server."
    )

    channel_id = get_setting(member.guild.id, "leave")

    if channel_id:
        channel = member.guild.get_channel(int(channel_id))

        if channel:
            try:
                await channel.send(
                    f"**{member}** left the server."
                )
            except discord.HTTPException:
                pass




@bot.command(name="gw")
@commands.has_permissions(administrator=True)
async def gw(ctx, duration: str, winners: int, *, prize: str):
    import re
    import random
    import asyncio
    import time

    match = re.fullmatch(
        r"(\d+)\s*(s|sec|m|min|h|hour|d|day)s?",
        duration.lower()
    )

    if not match or winners < 1:
        return await ctx.send(
            "Usage: `+gw 1h 2 1000 Robux`"
        )

    units = {
        "s": 1, "sec": 1,
        "m": 60, "min": 60,
        "h": 3600, "hour": 3600,
        "d": 86400, "day": 86400
    }

    seconds = int(match.group(1)) * units[match.group(2)]
    end_timestamp = int(time.time()) + seconds

    participants = set()

    class GWView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=None)

        @discord.ui.button(
            label="Participate (0)",
            emoji="🎉",
            style=discord.ButtonStyle.green
        )
        async def join(
            self,
            interaction: discord.Interaction,
            button: discord.ui.Button
        ):
            await interaction.response.defer(ephemeral=True)

            if interaction.user.bot:
                return await interaction.followup.send(
                    "Bots cannot participate!",
                    ephemeral=True
                )

            if interaction.user.id in participants:
                participants.remove(interaction.user.id)
                msg = "You left the giveaway!"
            else:
                participants.add(interaction.user.id)
                msg = "You joined the giveaway!"

            button.label = f"Participate ({len(participants)})"

            await interaction.message.edit(view=self)
            await interaction.followup.send(msg, ephemeral=True)

    view = GWView()

    embed = discord.Embed(
        title="🎉 GIVEAWAY",
        description=(
            f"**Prize:** {prize}\n"
            f"**Winners:** {winners}\n"
            f"**Hosted by:** {ctx.author.mention}\n"
            f"**Participants:** 0\n"
            f"**Ends:** <t:{end_timestamp}:R>\n\n"
            "Click below to participate!"
        ),
        color=discord.Color.blue()
    )

    embed.set_footer(text="SKELM • Giveaway")

    message = await ctx.send(embed=embed, view=view)

    await asyncio.sleep(seconds)

    view.stop()

    for item in view.children:
        item.disabled = True

    if participants:
        selected = random.sample(
            list(participants),
            min(winners, len(participants))
        )

        mentions = ", ".join(f"<@{uid}>" for uid in selected)

        embed.title = "🎉 GIVEAWAY ENDED"
        embed.description = (
            f"**Prize:** {prize}\n"
            f"**Winners:** {mentions}\n"
            f"**Participants:** {len(participants)}"
        )

        await ctx.send(
            f"🎉 Congratulations {mentions}! "
            f"You won **{prize}**!"
        )

    else:
        embed.title = "🎉 GIVEAWAY ENDED"
        embed.description = (
            f"**Prize:** {prize}\n"
            "**Winner:** Nobody\n"
            "**Participants:** 0"
        )

        await ctx.send(
            f"No one entered the giveaway for **{prize}**."
        )

    await message.edit(embed=embed, view=view)


@bot.command(name="gwhelp")
async def gwhelp(ctx):
    embed = discord.Embed(
        title="🎉 Giveaway Help",
        description=(
            "**Usage:**\n"
            "`+gw duration winners prize`\n\n"
            "**Examples:**\n"
            "`+gw 1h 2 1000 Robux`\n"
            "`+gw 30min 1 Discord Nitro Basic`\n"
            "`+gw 2d 3 Exclusive SKELM Role`\n\n"
            "**Time formats:**\n"
            "`s` = Seconds\n"
            "`m` = Minutes\n"
            "`h` = Hours\n"
            "`d` = Days"
        ),
        color=discord.Color.blue()
    )

    await ctx.send(embed=embed)


# =========================
# PUBLIC COMMANDS
# =========================

@bot.command()
async def ping(ctx):
    await ctx.send(
        f"Pong! `{round(bot.latency * 1000)}ms`"
    )


@bot.command()
async def avatar(ctx, member: discord.Member = None):

    member = member or ctx.author

    embed = discord.Embed(
        title=f"{member}'s Avatar",
        color=discord.Color.blurple()
    )

    embed.set_image(url=member.display_avatar.url)

    await ctx.send(embed=embed)


@bot.command()
async def userinfo(ctx, member: discord.Member = None):

    member = member or ctx.author

    embed = discord.Embed(
        title="User Information",
        color=discord.Color.blurple()
    )

    embed.add_field(
        name="Username",
        value=str(member)
    )

    embed.add_field(
        name="ID",
        value=member.id
    )

    embed.add_field(
        name="Account Created",
        value=discord.utils.format_dt(member.created_at, style="D"),
        inline=False
    )

    if member.joined_at:
        embed.add_field(
            name="Joined Server",
            value=discord.utils.format_dt(member.joined_at, style="D"),
            inline=False
        )

    embed.set_thumbnail(url=member.display_avatar.url)

    await ctx.send(embed=embed)


@bot.command()
@commands.guild_only()
async def serverinfo(ctx):

    guild = ctx.guild

    embed = discord.Embed(
        title=guild.name,
        color=discord.Color.blurple()
    )

    embed.add_field(
        name="Server ID",
        value=guild.id
    )

    embed.add_field(
        name="Members",
        value=guild.member_count
    )

    embed.add_field(
        name="Owner",
        value=str(guild.owner)
    )

    embed.add_field(
        name="Channels",
        value=len(guild.channels)
    )

    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    await ctx.send(embed=embed)


# =========================
# SKELM PHOTO COMMAND
# =========================

@bot.command(name="skelm")
async def skelm(ctx):

    if not os.path.exists(IMAGE_FOLDER):
        return await ctx.send("The images folder was not found.")

    photos = [
        file for file in os.listdir(IMAGE_FOLDER)
        if file.lower().endswith(
            (".png", ".jpg", ".jpeg", ".gif", ".webp")
        )
    ]

    if not photos:
        return await ctx.send("No photos are available.")

    photo = random.choice(photos)
    photo_path = os.path.join(IMAGE_FOLDER, photo)

    try:
        await ctx.send(file=discord.File(photo_path))
    except discord.HTTPException:
        await ctx.send("Could not send this image.")


# =========================
# MODERATION
# =========================

@bot.command()
@commands.has_permissions(kick_members=True)
@commands.bot_has_permissions(kick_members=True)
async def kick(
    ctx,
    member: discord.Member,
    *,
    reason="No reason provided"
):

    await member.kick(reason=reason)

    await ctx.send(
        f"{member} has been kicked. Reason: {reason}"
    )

    await send_log(
        ctx.guild,
        f"{member} was kicked by {ctx.author}: {reason}"
    )


@bot.command()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def ban(
    ctx,
    member: discord.Member,
    *,
    reason="No reason provided"
):

    await member.ban(reason=reason)

    await ctx.send(
        f"{member} has been banned. Reason: {reason}"
    )

    await send_log(
        ctx.guild,
        f"{member} was banned by {ctx.author}: {reason}"
    )


@bot.command()
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def unban(ctx, user_id: int):

    user = await bot.fetch_user(user_id)

    await ctx.guild.unban(user)

    await ctx.send(
        f"{user} has been unbanned."
    )


@bot.command()
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def timeout(
    ctx,
    member: discord.Member,
    minutes: int,
    *,
    reason="No reason provided"
):

    if minutes < 1 or minutes > 40320:
        return await ctx.send(
            "Duration must be between 1 and 40320 minutes."
        )

    await member.timeout(
        timedelta(minutes=minutes),
        reason=reason
    )

    await ctx.send(
        f"{member} was timed out for {minutes} minutes."
    )

    await send_log(
        ctx.guild,
        f"{member} was timed out by {ctx.author} for {minutes} minutes. Reason: {reason}"
    )


@bot.command()
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def untimeout(ctx, member: discord.Member):

    await member.timeout(None)

    await ctx.send(
        f"Timeout removed for {member}."
    )


@bot.command()
@commands.has_permissions(moderate_members=True)
async def warn(
    ctx,
    member: discord.Member,
    *,
    reason="No reason provided"
):

    cursor.execute("""
        INSERT INTO warnings
        (guild_id, user_id, moderator_id, reason)
        VALUES (?, ?, ?, ?)
    """, (
        ctx.guild.id,
        member.id,
        ctx.author.id,
        reason
    ))

    db.commit()

    await ctx.send(
        f"{member.mention} has been warned. Reason: {reason}"
    )

    await send_log(
        ctx.guild,
        f"{member} was warned by {ctx.author}: {reason}"
    )


@bot.command()
@commands.has_permissions(moderate_members=True)
async def warnings(ctx, member: discord.Member):

    cursor.execute("""
        SELECT reason, moderator_id
        FROM warnings
        WHERE guild_id=? AND user_id=?
    """, (ctx.guild.id, member.id))

    results = cursor.fetchall()

    embed = discord.Embed(
        title=f"Warnings: {member}",
        color=discord.Color.orange()
    )

    if not results:
        embed.description = "No warnings."
    else:
        for i, (reason, moderator) in enumerate(results[:25], 1):
            embed.add_field(
                name=f"Warning {i}",
                value=f"Reason: {reason}\nModerator ID: {moderator}",
                inline=False
            )

        if len(results) > 25:
            embed.set_footer(text="Only the first 25 warnings are displayed.")

    await ctx.send(embed=embed)


@bot.command()
@commands.has_permissions(manage_messages=True)
@commands.bot_has_permissions(manage_messages=True)
async def purge(ctx, amount: int):

    if amount < 1 or amount > 100:
        return await ctx.send(
            "Choose an amount between 1 and 100."
        )

    deleted = await ctx.channel.purge(
        limit=amount + 1
    )

    await ctx.send(
        f"{max(0, len(deleted) - 1)} messages deleted.",
        delete_after=5
    )


@bot.command()
@commands.has_permissions(manage_channels=True)
async def slowmode(ctx, seconds: int):

    if seconds < 0 or seconds > 21600:
        return await ctx.send(
            "Choose between 0 and 21600 seconds."
        )

    await ctx.channel.edit(
        slowmode_delay=seconds
    )

    await ctx.send(
        f"Slowmode set to {seconds} seconds."
    )


@bot.command(name="say")
@commands.has_permissions(administrator=True)
async def say(ctx, *, message: str):

    await ctx.send(message)

    try:
        await ctx.message.delete()
    except discord.HTTPException:
        pass


# =========================
# CHANNEL MANAGEMENT
# =========================

@bot.command()
@commands.has_permissions(manage_channels=True)
async def lock(ctx):

    overwrite = ctx.channel.overwrites_for(
        ctx.guild.default_role
    )

    overwrite.send_messages = False

    await ctx.channel.set_permissions(
        ctx.guild.default_role,
        overwrite=overwrite
    )

    await ctx.send("Channel locked.")


@bot.command()
@commands.has_permissions(manage_channels=True)
async def unlock(ctx):

    overwrite = ctx.channel.overwrites_for(
        ctx.guild.default_role
    )

    overwrite.send_messages = None

    await ctx.channel.set_permissions(
        ctx.guild.default_role,
        overwrite=overwrite
    )

    await ctx.send("Channel unlocked.")


# =========================
# ROLE MANAGEMENT
# =========================

@bot.command()
@commands.has_permissions(manage_roles=True)
@commands.bot_has_permissions(manage_roles=True)
async def addrole(
    ctx,
    member: discord.Member,
    role: discord.Role
):

    await member.add_roles(role)

    await ctx.send(
        f"Added {role.mention} to {member.mention}."
    )


@bot.command()
@commands.has_permissions(manage_roles=True)
@commands.bot_has_permissions(manage_roles=True)
async def removerole(
    ctx,
    member: discord.Member,
    role: discord.Role
):

    await member.remove_roles(role)

    await ctx.send(
        f"Removed {role.mention} from {member.mention}."
    )


@bot.command()
@commands.has_permissions(manage_nicknames=True)
@commands.bot_has_permissions(manage_nicknames=True)
async def nick(
    ctx,
    member: discord.Member,
    *,
    nickname
):

    await member.edit(nick=nickname)

    await ctx.send(
        f"Nickname changed for {member.mention}."
    )


# =========================
# POLL
# =========================

@bot.command()
@commands.has_permissions(manage_messages=True)
async def poll(ctx, *, content):

    parts = content.split("|")

    if len(parts) < 3 or len(parts) > 11:
        return await ctx.send(
            "Usage: +poll Question | Option 1 | Option 2"
        )

    question = parts[0].strip()
    options = [option.strip() for option in parts[1:]]

    if any(not option for option in options):
        return await ctx.send("Poll options cannot be empty.")

    numbers = [
        "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣",
        "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"
    ]

    description = "\n".join(
        f"{numbers[i]} {option}"
        for i, option in enumerate(options)
    )

    embed = discord.Embed(
        title=question,
        description=description,
        color=discord.Color.blurple()
    )

    embed.set_footer(
        text=f"Poll by {ctx.author}"
    )

    msg = await ctx.send(embed=embed)

    for i in range(len(options)):
        await msg.add_reaction(numbers[i])


# =========================
# SERVER CONFIGURATION
# =========================

@bot.command()
@commands.has_permissions(administrator=True)
async def logs(ctx, channel: discord.TextChannel):

    set_setting(
        ctx.guild.id,
        "logs",
        channel.id
    )

    await ctx.send(
        f"Logs channel set to {channel.mention}."
    )


@bot.command()
@commands.has_permissions(administrator=True)
async def welcome(ctx, channel: discord.TextChannel):

    set_setting(
        ctx.guild.id,
        "welcome",
        channel.id
    )

    await ctx.send(
        f"Welcome channel set to {channel.mention}."
    )


@bot.command()
@commands.has_permissions(administrator=True)
async def leave(ctx, channel: discord.TextChannel):

    set_setting(
        ctx.guild.id,
        "leave",
        channel.id
    )

    await ctx.send(
        f"Leave channel set to {channel.mention}."
    )


@bot.command()
@commands.has_permissions(administrator=True)
async def antiinvite(ctx, state: str):

    state = state.lower()

    if state not in ["on", "off"]:
        return await ctx.send(
            "Usage: +antiinvite on/off"
        )

    set_setting(
        ctx.guild.id,
        "antiinvite",
        state
    )

    await ctx.send(
        f"Anti-invite: {state}"
    )


# =========================
# GLOBAL BOT BLACKLIST
# =========================

@bot.group(invoke_without_command=True)
@commands.is_owner()
async def bl(ctx):

    await ctx.send(
        "Usage: +bl add/remove/list"
    )


@bl.command(name="add")
@commands.is_owner()
async def bl_add(ctx, user_id: int):

    cursor.execute(
        "INSERT OR IGNORE INTO blacklist (user_id) VALUES (?)",
        (user_id,)
    )

    db.commit()

    await ctx.send(
        f"User `{user_id}` added to SKELM's global blacklist."
    )


@bl.command(name="remove")
@commands.is_owner()
async def bl_remove(ctx, user_id: int):

    cursor.execute(
        "DELETE FROM blacklist WHERE user_id=?",
        (user_id,)
    )

    db.commit()

    await ctx.send(
        f"User `{user_id}` removed from the blacklist."
    )


@bl.command(name="list")
@commands.is_owner()
async def bl_list(ctx):

    cursor.execute(
        "SELECT user_id FROM blacklist"
    )

    users = cursor.fetchall()

    if not users:
        return await ctx.send("Blacklist is empty.")

    result = "\n".join(
        str(user[0]) for user in users
    )

    await ctx.send(
        f"```{result[:1900]}```"
    )


# =========================
# HELP
# =========================

@bot.command()
async def help(ctx):

    embed = discord.Embed(
        title="SKELM Commands",
        description="Prefix: `+`",
        color=discord.Color.blurple()
    )

    embed.add_field(
        name="Everyone",
        value=(
            "`+ping` `+avatar` `+userinfo`\n"
            "`+serverinfo` `+skelm`"
        ),
        inline=False
    )

    embed.add_field(
        name="Moderation",
        value=(
            "`+kick` `+ban` `+unban`\n"
            "`+timeout` `+untimeout`\n"
            "`+warn` `+warnings`\n"
            "`+purge` `+slowmode` `+poll`"
        ),
        inline=False
    )

    embed.add_field(
        name="Administration",
        value=(
            "`+lock` `+unlock` `+addrole`\n"
            "`+removerole` `+nick`\n"
            "`+logs` `+welcome` `+leave`\n"
            "`+antiinvite` `+say`"
        ),
        inline=False
    )

    embed.set_footer(
        text="SKELM | All-in-One Discord Bot"
    )

    await ctx.send(embed=embed)


# =========================
# ERROR HANDLER
# =========================

@bot.event
async def on_command_error(ctx, error):

    if isinstance(error, commands.CommandNotFound):
        return

    if isinstance(error, commands.NotOwner):
        return await ctx.send("This command is only for the bot owner.")

    if isinstance(error, commands.MissingPermissions):
        return await ctx.send(
            "You don't have permission to use this command."
        )

    if isinstance(error, commands.BotMissingPermissions):
        return await ctx.send(
            "SKELM is missing the required permissions."
        )

    if isinstance(error, commands.MissingRequiredArgument):
        return await ctx.send(
            "Missing argument. Check +help."
        )

    if isinstance(error, commands.MemberNotFound):
        return await ctx.send("Member not found.")

    if isinstance(error, commands.UserNotFound):
        return await ctx.send("User not found.")

    if isinstance(error, commands.RoleNotFound):
        return await ctx.send("Role not found.")

    if isinstance(error, commands.ChannelNotFound):
        return await ctx.send("Channel not found.")

    if isinstance(error, commands.BadArgument):
        return await ctx.send("Invalid argument.")

    if isinstance(error, commands.NoPrivateMessage):
        return await ctx.send("This command can only be used in a server.")

    if isinstance(error, commands.CommandInvokeError):
        original = error.original
        print(f"Command error: {original}")

        if isinstance(original, discord.Forbidden):
            return await ctx.send(
                "SKELM does not have permission to do that."
            )

        if isinstance(original, discord.NotFound):
            return await ctx.send(
                "The requested Discord item could not be found."
            )

        return await ctx.send(
            "An error occurred while executing this command."
        )

    print(f"Error: {error}")


# =========================
# RENDER WEB SERVER
# =========================

app = Flask(__name__)


@app.route("/")
def home():
    return "SKELM Bot is running!", 200


@app.route("/health")
def health():
    return "OK", 200


def run_web():
    port = int(os.environ.get("PORT", 10000))

    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True,
        use_reloader=False
    )


# =========================
# START
# =========================

if __name__ == "__main__":

    if not TOKEN:
        raise RuntimeError(
            "DISCORD_TOKEN environment variable is missing."
        )

    web_thread = threading.Thread(
        target=run_web,
        daemon=True
    )

    web_thread.start()

    bot.run(TOKEN)

