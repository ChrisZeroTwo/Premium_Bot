import discord
from discord.ext import commands, tasks
import json
import os
import datetime
import typing
import asyncio
import math
from statistics import mean

# --- Konfiguration --- o
BOT_TOKEN = 'MTM3ODAxNzkwNTQ1ODgxMDk2MA.G8_JHa.0g-3xgjWkFCchLNq9OxMZ7Kz1l8zi2zmHN0m6'
GUILD_ID = 1312815784560562186
LEAVE_LOG_CHANNEL_ID = 1314963059034554518
MONTHLY_RESET_LOG_CHANNEL_ID = 1314956364920918147  

PLAYER_DATA_PATH = r'C:\DayZServer\servers\1_Nicki\profiles\Hunter_Mods\HM_Season_Pass\Players'
ACTIVE_SEASON_SETTINGS_FILE = r'C:\DayZServer\servers\1_Nicki\profiles\Hunter_Mods\HM_Season_Pass\HM_Settings_Season_Pass.json'
MONTHLY_TEMPLATE_SETTINGS_PATH = r'C:\DayZServer\servers\1_Nicki\profiles\Hunter_Mods\HM_Season_Pass\Vorlagen'

REGISTRATIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'registrations.json')

XP_SCALING_TOP_PLAYERS_AVERAGE = 3
XP_SCALING_FACTOR_K = 1.05
XP_MINIMUM = 25000

# Statische Proportionen der XP-Dauer jedes Levels (basierend auf 93600 Gesamt-XP der Beispiel-Season)
STATIC_XP_LEVEL_DURATIONS_PROPORTIONS = [
    300/93600, 300/93600, 400/93600, 400/93600, 500/93600, 600/93600, 700/93600, 
    800/93600, 900/93600, 1000/93600, 1100/93600, 1300/93600, 1400/93600, 
    1600/93600, 1900/93600, 2100/93600, 2400/93600, 2800/93600, 3200/93600, 
    3600/93600, 4100/93600, 4700/93600, 5400/93600, 6100/93600, 7000/93600, 
    7900/93600, 9000/93600, 10300/93600, 11800/93600
]

# --- Bot Setup ---
intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix='!', intents=intents)

# --- Hilfsfunktionen ---
def load_registrations():
    try:
        with open(REGISTRATIONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def save_registrations(registrations):
    with open(REGISTRATIONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(registrations, f, indent=4)

def _load_dayz_premium_json():
    try:
        with open(ACTIVE_SEASON_SETTINGS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"FEHLER: DayZ Einstellungsdatei nicht gefunden: {ACTIVE_SEASON_SETTINGS_FILE}")
        return None
    except json.JSONDecodeError:
        print(f"FEHLER: DayZ Einstellungsdatei ({ACTIVE_SEASON_SETTINGS_FILE}) ist fehlerhaft.")
        return None

def _save_dayz_premium_json(data):
    try:
        with open(ACTIVE_SEASON_SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"FEHLER beim Schreiben der DayZ Einstellungsdatei: {e}")
        return False

async def update_dayz_premium_list_from_registrations():
    print("Aktualisiere playerPremiumList in DayZ JSON...")
    registrations = load_registrations()
    active_premium_steam_ids = [
        data['steam_id'] for data in registrations.values() 
        if data.get('active_on_discord') and data.get('steam_id')
    ]
    
    dayz_settings_data = _load_dayz_premium_json()
    if dayz_settings_data is None: return False

    dayz_settings_data["playerPremiumList"] = active_premium_steam_ids
    
    if _save_dayz_premium_json(dayz_settings_data):
        print(f"playerPremiumList erfolgreich aktualisiert mit {len(active_premium_steam_ids)} Einträgen.")
        return True
    else:
        print("FEHLER beim Speichern der DayZ JSON nach Update der playerPremiumList.")
        return False

def mask_steam_id(steam_id_str):
    """Maskiert eine SteamID und kennzeichnet sie als 'SteamID: ...'."""
    if isinstance(steam_id_str, str) and len(steam_id_str) == 17 and steam_id_str.isdigit():
        # Gibt jetzt "SteamID: .......1234" zurück.
        # Das passt gut in die 20 Zeichen breite Namensspalte.
        return f"SteamID: .......{steam_id_str[-4:]}"
    return steam_id_str

def calculate_new_xp_levels(ziel_max_xp, template_levels_with_rewards):
    new_levels = []
    new_durations_raw = [prop * ziel_max_xp for prop in STATIC_XP_LEVEL_DURATIONS_PROPORTIONS]
    new_durations_rounded = [round(d) for d in new_durations_raw]
    
    current_sum = sum(new_durations_rounded)
    diff = round(ziel_max_xp - current_sum)
    if new_durations_rounded:
        new_durations_rounded[-1] += diff

    current_xp = 0
    for i, duration in enumerate(new_durations_rounded):
        start_xp = current_xp
        end_xp = start_xp + duration
        level_template = template_levels_with_rewards[i] if i < len(template_levels_with_rewards) else {}
        new_level_data = {
            "startExp": start_xp, "endExp": end_xp,
            "free_reward": level_template.get("free_reward", {}),
            "premium_reward": level_template.get("premium_reward", {})
        }
        new_levels.append(new_level_data)
        current_xp = end_xp
    return new_levels

async def get_leaderboard_player_scores():
    """Sammelt und sortiert Spielerdaten für das Leaderboard."""
    if not os.path.exists(PLAYER_DATA_PATH):
        print(f"FEHLER: Spielerdaten-Verzeichnis nicht gefunden: {PLAYER_DATA_PATH}")
        return [] # Leere Liste zurückgeben
    
    player_scores = []
    for filename in os.listdir(PLAYER_DATA_PATH):
        if filename.endswith(".json"):
            steam_id_from_file = filename[:-5]
            if not (len(steam_id_from_file) == 17 and steam_id_from_file.isdigit()):
                continue
            
            filepath = os.path.join(PLAYER_DATA_PATH, filename)
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                experience = data.get("experience")
                if experience is not None:
                    player_scores.append({"xp": float(experience), "steam_id": steam_id_from_file})
            except Exception as e:
                print(f"WARNUNG: Fehler beim Verarbeiten der Spielerdatei {filepath}: {e}")
                
    # Sortiere nach XP (absteigend)
    player_scores.sort(key=lambda x: -x["xp"])
    return player_scores

# --- Bot Events ---
@bot.event
async def on_ready():
    print(f'Bot ist eingeloggt als {bot.user.name}')
    print('Starte geplante Aufgaben...')
    if not scheduled_monthly_reset.is_running():
        scheduled_monthly_reset.start()
    print('------')

@bot.event
async def on_member_join(member):
    registrations = load_registrations()
    discord_id = str(member.id)
    if discord_id in registrations:
        registrations[discord_id]["active_on_discord"] = True
        save_registrations(registrations)
        await update_dayz_premium_list_from_registrations()
        print(f"User {member.name} wieder beigetreten, als aktiv markiert.")

@bot.event
async def on_member_remove(member):
    """Wird aufgerufen, wenn ein Mitglied den Server verlässt (mit erweiterter Fehlersuche)."""
    # --- DEBUGGING START ---
    print("\n" + "="*50)
    print(f"DEBUG: [SCHRITT 1] Event 'on_member_remove' wurde ausgelöst!")
    print(f"DEBUG: Betroffener User: {member.name} ({member.id})")
    
    log_channel_id_debug = LEAVE_LOG_CHANNEL_ID
    print(f"DEBUG: [SCHRITT 2] Suche nach Log-Kanal mit der konfigurierten ID: {log_channel_id_debug}")
    
    log_channel = bot.get_channel(log_channel_id_debug)
    
    if not log_channel:
        print("DEBUG: [FEHLER!] Log-Kanal wurde NICHT gefunden.")
        print("DEBUG: Mögliche Ursachen: Die Kanal-ID ist falsch, der Kanal wurde gelöscht oder der Bot hat keine 'Kanal anzeigen'-Berechtigung dafür.")
        print("="*50 + "\n")
        return # Wichtig: Funktion hier beenden

    print(f"DEBUG: Log-Kanal '{log_channel.name}' wurde erfolgreich gefunden.")
    
    registrations = load_registrations()
    discord_id = str(member.id)
    
    print(f"DEBUG: [SCHRITT 3] Prüfe, ob die Discord ID '{discord_id}' in 'registrations.json' existiert...")
    
    if discord_id in registrations:
        print("DEBUG: User wurde in 'registrations.json' gefunden. Starte Logik für 'registrierte User'.")
        
        registrations[discord_id]["active_on_discord"] = False
        save_registrations(registrations)
        print("DEBUG: Status in 'registrations.json' auf 'active_on_discord: False' gesetzt und gespeichert.")
        
        print("DEBUG: [SCHRITT 4] Rufe 'update_dayz_premium_list_from_registrations()' auf...")
        update_success = await update_dayz_premium_list_from_registrations()
        
        if update_success:
            print("DEBUG: 'update_dayz_premium_list_from_registrations()' war erfolgreich.")
        else:
            print("DEBUG: [FEHLER!] 'update_dayz_premium_list_from_registrations()' hat einen Fehler gemeldet.")

        print("DEBUG: [SCHRITT 5] Versuche, die Log-Nachricht in den Discord-Kanal zu senden...")
        try:
            steam_id = registrations[discord_id].get("steam_id", "UNBEKANNT")
            user_display_name = f"{member.name}#{member.discriminator}"
            embed = discord.Embed(title="🚶 Mitglied hat Server verlassen (Status geändert)",
                                  description=f"**User:** {member.mention} ({user_display_name})\n**SteamID:** `{steam_id}`",
                                  color=discord.Color.orange())
            embed.add_field(name="Aktion:", value="Der User wurde als 'inaktiv' markiert und von der Premium-Liste entfernt.", inline=False)
            embed.set_thumbnail(url=member.display_avatar.url)
            embed.set_footer(text=f"Zeitpunkt: {datetime.datetime.now().strftime('%d.%m.%Y %H:%M:%S')}")
            await log_channel.send(embed=embed)
            print("DEBUG: Log-Nachricht erfolgreich gesendet.")
        except Exception as e:
            print(f"DEBUG: [FEHLER!] Beim Senden der Log-Nachricht ist eine Exception aufgetreten: {e}")

    else:
        print("DEBUG: User wurde NICHT in 'registrations.json' gefunden. Starte Logik für 'nicht registrierte User'.")
        # Logik für nicht registrierte User
        try:
            user_display_name = f"{member.name}#{member.discriminator}"
            embed = discord.Embed(title="💨 Mitglied hat Server verlassen (Nicht registriert)",
                                  description=f"**User:** {member.mention} ({user_display_name}) war nicht im Bot für den Season Pass registriert.",
                                  color=discord.Color.light_grey())
            embed.set_thumbnail(url=member.display_avatar.url)
            await log_channel.send(embed=embed)
            print("DEBUG: Log-Nachricht für 'nicht registrierten User' erfolgreich gesendet.")
        except Exception as e:
            print(f"DEBUG: [FEHLER!] Beim Senden der Log-Nachricht für 'nicht registrierten User' ist eine Exception aufgetreten: {e}")
            
    print("DEBUG: 'on_member_remove' Funktion wurde vollständig durchlaufen.")
    print("="*50 + "\n")
    # --- DEBUGGING ENDE ---

# --- User Befehle ---
@bot.command(name='premium_register')
async def premium_register(ctx, steam_id_input: str):
    discord_id = str(ctx.author.id)
    if not (steam_id_input.isdigit() and len(steam_id_input) == 17):
        await ctx.send("Ungültige SteamID64. Sie muss 17 Ziffern haben.")
        return

    registrations = load_registrations()
    for reg_discord_id, data in registrations.items():
        if data.get("steam_id") == steam_id_input and reg_discord_id != discord_id and data.get("active_on_discord"):
            await ctx.send(f"Diese SteamID ist bereits von einem anderen aktiven User registriert.")
            return

    user_data = registrations.get(discord_id, {})
    user_data["steam_id"] = steam_id_input
    user_data["active_on_discord"] = True
    registrations[discord_id] = user_data
    save_registrations(registrations)
    
    if await update_dayz_premium_list_from_registrations():
        await ctx.send(f'Danke, {ctx.author.mention}! Deine SteamID `{steam_id_input}` wurde für den Premium-Status registriert. Änderungen werden beim nächsten Server-Neustart aktiv.')
    else:
        await ctx.send('Registrierung gespeichert, aber Fehler beim Update der Server-Liste. Kontaktiere einen Admin.')

# --- Admin Befehle ---
@bot.command(name='leaderboard', aliases=['rangliste'])
async def leaderboard(ctx, top_n: typing.Optional[int] = None):
    """Zeigt eine Rangliste der Spieler basierend auf ihrer Erfahrung an."""
    # Prüfen, ob der User Admin ist. Wenn nicht, wird die Top-N-Anzahl auf 10 festgelegt.
    if not ctx.author.guild_permissions.administrator:
        top_n = 10

    if top_n is not None and top_n <= 0:
        await ctx.send("Bitte gib eine positive Zahl an.")
        return

    player_scores = await get_leaderboard_player_scores()
    player_scores_with_xp = [p for p in player_scores if p.get('xp', 0) > 0]

    if not player_scores_with_xp:
        await ctx.send("Es gibt aktuell keine Spieler mit mehr als 0 XP.")
        return

    player_scores_to_display = player_scores_with_xp[:top_n] if top_n else player_scores_with_xp
    
    embed_title = "🏆 Rangliste Season Pass"
    if top_n: embed_title += f" (Top {len(player_scores_to_display)})"

    # Das Haupt-Embed, das das Podium enthalten wird
    main_embed = discord.Embed(title=embed_title, color=discord.Color.gold())

    registrations = load_registrations()
    steam_to_discord_id_map = {data['steam_id']: discord_id for discord_id, data in registrations.items() if data.get('steam_id')}

   # --- NEU: Spezielle Behandlung für die Top 3 (untereinander mit kleinerem Abstand) ---
    top_3_players = player_scores_to_display[:3]
    other_players = player_scores_to_display[3:]
    
    rank_emojis = {1: "🥇", 2: "🥈", 3: "🥉"}

    # Füge einen unsichtbaren Abstandshalter für mehr Luft nach oben hinzu
    if top_3_players:
        main_embed.add_field(name='\u200b', value='\u200b', inline=False)

    for rank, player_data in enumerate(top_3_players, 1):
        steam_id = player_data['steam_id']
        display_name = mask_steam_id(steam_id)
        discord_id = steam_to_discord_id_map.get(steam_id)
        if discord_id:
            member = ctx.guild.get_member(int(discord_id))
            if member: display_name = member.display_name

        xp_str = f"**{player_data['xp']:.0f} XP**"
        
        # Füge das Feld für den Spieler hinzu
        main_embed.add_field(name=f"{rank_emojis[rank]} Platz {rank}", value=f"{display_name}\n{xp_str}", inline=False)
        
        # Füge einen KLEINEREN Abstandshalter hinzu, aber nicht nach dem letzten
        if rank < len(top_3_players):
            main_embed.add_field(name="", value="", inline=False)

    # Sende das Podium-Embed zuerst
    await ctx.send(embed=main_embed)

    # --- NEU: Tabelle für die restlichen Spieler mit Paginierung für Feld-Limit ---
    if other_players:
        table_lines = []
        rank_w, name_w, xp_w = 4, 20, 11

        header = f"{'#':<{rank_w}} {'Spieler':<{name_w}} {'XP':>{xp_w}}"
        separator = f"{'-'*rank_w} {'-'*name_w} {'-'*xp_w}"
        
        for rank, player_data in enumerate(other_players, 4):
            rank_str = str(rank) + '.'
            steam_id = player_data['steam_id']
            display_name = mask_steam_id(steam_id)
            discord_id = steam_to_discord_id_map.get(steam_id)
            if discord_id:
                member = ctx.guild.get_member(int(discord_id))
                if member: display_name = member.display_name
            
            if len(display_name) > name_w: display_name = display_name[:name_w-3] + '...'
            
            xp_str = f"{player_data['xp']:.0f} XP"
            table_lines.append(f"{rank_str:<{rank_w}} {display_name:<{name_w}} {xp_str:>{xp_w}}")

        # Teile die Tabellenzeilen in Blöcke auf, die das 1024-Zeichen-Limit nicht überschreiten
        current_table_part = ""
        page_num = 1
        for line in table_lines:
            # Prüfe, ob die nächste Zeile plus Header und Code-Block-Formatierung das Limit sprengen würde
            if len(current_table_part) + len(line) + len(header) + len(separator) + 10 > 1024:
                # Sende den bisherigen Teil in einem neuen Embed
                table_embed = discord.Embed(color=discord.Color.gold())
                table_embed.add_field(
                    name=f"Weitere Platzierungen (Seite {page_num})", 
                    value=f"```{header}\n{separator}\n{current_table_part}```", 
                    inline=False
                )
                await ctx.send(embed=table_embed)
                # Beginne einen neuen Teil
                current_table_part = line + "\n"
                page_num += 1
            else:
                current_table_part += line + "\n"
        
        # Sende den letzten verbleibenden Teil
        if current_table_part:
            table_embed = discord.Embed(color=discord.Color.gold())
            table_embed.add_field(
                name=f"Weitere Platzierungen (Seite {page_num})", 
                value=f"```{header}\n{separator}\n{current_table_part}```", 
                inline=False
            )
            await ctx.send(embed=table_embed)

@bot.command(name='admin_season_reset')
@commands.has_permissions(administrator=True)
async def admin_season_reset(ctx):
    """Führt den monatlichen Season-Reset manuell aus. **VORSICHT!**"""
    await ctx.send(f"⚠️ **WARNUNG:** Du bist im Begriff, den Season-Reset manuell auszulösen.\n"
                 f"Dieser Vorgang kann **nicht** rückgängig gemacht werden. Tippe `JA, ICH WILL DEN RESET` um fortzufahren.")
    
    def check(m): return m.author == ctx.author and m.channel == ctx.channel and m.content == "JA, ICH WILL DEN RESET"
    try:
        await bot.wait_for('message', timeout=30.0, check=check)
    except asyncio.TimeoutError:
        await ctx.send("Reset-Bestätigung nicht erhalten. Vorgang abgebrochen.")
        return
    
    await ctx.send("Bestätigung erhalten. Starte manuellen Reset-Prozess...")
    await perform_monthly_season_reset(ctx=ctx)


@bot.command(name='admin_add_premium')
@commands.has_permissions(administrator=True)
async def admin_add_premium(ctx, member: discord.Member, steam_id_input: str):
    """Fügt einen User manuell hinzu oder reaktiviert ihn."""
    discord_id_to_add = str(member.id)
    if not (steam_id_input.isdigit() and len(steam_id_input) == 17):
        await ctx.send("Ungültige SteamID64. Sie muss 17 Ziffern haben.")
        return

    registrations = load_registrations()
    for reg_discord_id, data in registrations.items():
        if data.get("steam_id") == steam_id_input and reg_discord_id != discord_id_to_add and data.get("active_on_discord"):
            other_member = ctx.guild.get_member(int(reg_discord_id))
            await ctx.send(f"Diese SteamID ist bereits von einem anderen aktiven User ({other_member.mention if other_member else 'ID: ' + reg_discord_id}) registriert.")
            return

    user_data = registrations.get(discord_id_to_add, {})
    user_data["steam_id"] = steam_id_input
    user_data["active_on_discord"] = True
    registrations[discord_id_to_add] = user_data
    save_registrations(registrations)
    
    if await update_dayz_premium_list_from_registrations():
        await ctx.send(f"✅ Premium-Status für {member.mention} (SteamID: `{steam_id_input}`) wurde erfolgreich hinzugefügt/aktiviert.")
    else:
        await ctx.send(f"Registrierung für {member.mention} gespeichert, aber Fehler beim Update der DayZ Premium-Liste.")

@admin_add_premium.error
async def admin_add_premium_error(ctx, error):
    if isinstance(error, commands.MissingPermissions): await ctx.send("Du hast keine Berechtigung für diesen Befehl.")
    elif isinstance(error, commands.MissingRequiredArgument): await ctx.send("Benutzung: `!admin_add_premium @User SteamID64`")
    elif isinstance(error, commands.MemberNotFound): await ctx.send(f"User '{error.argument}' nicht gefunden.")
    else: print(f"Fehler im Befehl admin_add_premium: {error}")

@bot.command(name='admin_remove_premium_by_discord')
@commands.has_permissions(administrator=True)
async def admin_remove_premium_by_discord(ctx, member: discord.Member):
    """Deaktiviert den Premium-Status für einen User anhand seines Discord-Accounts."""
    discord_id_to_deactivate = str(member.id)
    registrations = load_registrations()

    if discord_id_to_deactivate in registrations:
        registrations[discord_id_to_deactivate]["active_on_discord"] = False
        save_registrations(registrations)
        steam_id = registrations[discord_id_to_deactivate].get("steam_id", "UNBEKANNT")
        
        if await update_dayz_premium_list_from_registrations():
            await ctx.send(f"✅ Premium-Status für {member.mention} (SteamID: `{steam_id}`) wurde deaktiviert.")
        else:
            await ctx.send(f"Status für {member.mention} in der Bot-Registrierung deaktiviert, aber Fehler beim Update der DayZ-Liste.")
    else:
        await ctx.send(f"{member.mention} wurde nicht in der Bot-Registrierung gefunden.")

@admin_remove_premium_by_discord.error
async def admin_remove_premium_by_discord_error(ctx, error):
    if isinstance(error, commands.MissingPermissions): await ctx.send("Du hast keine Berechtigung für diesen Befehl.")
    elif isinstance(error, commands.MissingRequiredArgument): await ctx.send("Benutzung: `!admin_remove_premium_by_discord @User`")
    elif isinstance(error, commands.MemberNotFound): await ctx.send(f"User '{error.argument}' nicht gefunden.")
    else: print(f"Fehler im Befehl admin_remove_premium_by_discord: {error}")

@bot.command(name='admin_remove_premium_by_steamid')
@commands.has_permissions(administrator=True)
async def admin_remove_premium_by_steamid(ctx, steam_id_to_find: str):
    """Deaktiviert den Premium-Status für einen User anhand seiner SteamID."""
    if not (steam_id_to_find.isdigit() and len(steam_id_to_find) == 17):
        await ctx.send("Ungültige SteamID64.")
        return

    registrations = load_registrations()
    discord_id_found = None
    for d_id, data in registrations.items():
        if data.get("steam_id") == steam_id_to_find:
            discord_id_found = d_id
            break
    
    if discord_id_found:
        registrations[discord_id_found]["active_on_discord"] = False
        save_registrations(registrations)
        member = ctx.guild.get_member(int(discord_id_found))
        member_name = member.mention if member else f"User (ID: {discord_id_found})"
        
        if await update_dayz_premium_list_from_registrations():
            await ctx.send(f"✅ Premium-Status für User mit SteamID `{steam_id_to_find}` ({member_name}) wurde deaktiviert.")
        else:
            await ctx.send(f"Status für User mit SteamID `{steam_id_to_find}` deaktiviert, aber Fehler beim Update der DayZ-Liste.")
    else:
        await ctx.send(f"Kein User mit SteamID `{steam_id_to_find}` in der Bot-Registrierung gefunden.")

@admin_remove_premium_by_steamid.error
async def admin_remove_premium_by_steamid_error(ctx, error):
    if isinstance(error, commands.MissingPermissions): await ctx.send("Du hast keine Berechtigung für diesen Befehl.")
    elif isinstance(error, commands.MissingRequiredArgument): await ctx.send("Benutzung: `!admin_remove_premium_by_steamid SteamID64`")
    else: print(f"Fehler im Befehl admin_remove_premium_by_steamid: {error}")

@bot.command(name='admin_list_premium')
@commands.has_permissions(administrator=True)
async def admin_list_premium(ctx):
    """Listet alle im Bot registrierten User und ihren Status auf."""
    registrations = load_registrations()
    if not registrations:
        await ctx.send("Es sind keine User im Bot registriert.")
        return

    embed = discord.Embed(title="📋 Liste aller registrierten User", color=discord.Color.blue())
    output_lines = []
    for discord_id_str, data in registrations.items():
        member = ctx.guild.get_member(int(discord_id_str))
        member_display = member.display_name if member else f"User (ID: {discord_id_str})"
        steam_id = data.get("steam_id", "N/A")
        is_active = "✅ Aktiv" if data.get("active_on_discord") else "❌ Inaktiv"
        output_lines.append(f"**{member_display}**: `{steam_id}` - *Status: {is_active}*")

    # Paginierung für lange Listen
    current_description = ""
    for line in output_lines:
        if len(current_description) + len(line) > 3000: # Limit für Embed Description, mit Puffer
            embed.description = current_description
            await ctx.send(embed=embed)
            current_description = line + "\n"
            embed = discord.Embed(color=discord.Color.blue()) # Neues Embed für nächste Seite
        else:
            current_description += line + "\n"
    
    if current_description:
        embed.description = current_description
        await ctx.send(embed=embed)

@bot.command(name='admin_check_dayz_json')
@commands.has_permissions(administrator=True)
async def admin_check_dayz_json(ctx):
    """Listet alle SteamIDs, die aktuell in der DayZ Premium JSON stehen."""
    dayz_data = _load_dayz_premium_json()
    if dayz_data is None:
        await ctx.send("Fehler beim Laden der DayZ-Einstellungsdatei.")
        return

    premium_steam_ids = dayz_data.get("playerPremiumList", [])
    if not premium_steam_ids:
        await ctx.send("Die `playerPremiumList` in der DayZ JSON ist leer.")
        return

    registrations = load_registrations()
    steam_to_discord_map = {data['steam_id']: discord_id for discord_id, data in registrations.items() if data.get('steam_id')}

    embed = discord.Embed(title="📄 Inhalt der `playerPremiumList`", color=discord.Color.dark_green())
    output_lines = []
    for steam_id in premium_steam_ids:
        user_info = f"`{steam_id}`"
        discord_id_str = steam_to_discord_map.get(steam_id)
        if discord_id_str and (reg_data := registrations.get(discord_id_str)):
            member = ctx.guild.get_member(int(discord_id_str))
            status = "✅" if reg_data.get("active_on_discord") else "❌"
            user_info += f" - {status} {member.display_name if member else 'User (ID: ' + discord_id_str + ')'}"
        else:
            user_info += " - (Nicht im Bot registriert)"
        output_lines.append(user_info)
    
    embed.description = "\n".join(output_lines)
    await ctx.send(embed=embed)


@bot.command(name='admin_hilfe', aliases=['admin_help'])
@commands.has_permissions(administrator=True)
async def admin_hilfe(ctx):
    """Listet alle verfügbaren Admin-Befehle für diesen Bot auf."""
    embed = discord.Embed(
        title="Admin-Befehlsübersicht 🛠️",
        description="Hier sind die verfügbaren Admin-Befehle für den Season Pass Bot:",
        color=discord.Color.blue()
    )
    embed.add_field(name="`!premium_register <SteamID64>`", value="Registriert die eigene SteamID64 für den Premium-Status.\n*(User-Befehl, zur Vollständigkeit gelistet)*", inline=False)
    embed.add_field(name="`!leaderboard [Anzahl]` oder `!rangliste [Anzahl]`", value="Zeigt eine Rangliste der Spieler. Admins können mit `[Anzahl]` die Top X bestimmen oder ohne `Anzahl` alle Spieler sehen. User sehen immer die Top 10.", inline=False)
    embed.add_field(name="`!admin_add_premium <@User> <SteamID64>`", value="Fügt einen User manuell hinzu oder reaktiviert ihn.", inline=False)
    embed.add_field(name="`!admin_remove_premium_by_discord <@User>`", value="Deaktiviert den Premium-Status für einen Discord-User.", inline=False)
    embed.add_field(name="`!admin_remove_premium_by_steamid <SteamID64>`", value="Deaktiviert den Premium-Status für die zugehörige SteamID.", inline=False)
    embed.add_field(name="`!admin_list_premium`", value="Listet alle im Bot registrierten User und ihren Aktiv-Status auf.", inline=False)
    embed.add_field(name="`!admin_check_dayz_json`", value="Zeigt den Inhalt der `playerPremiumList` aus der DayZ-Datei an.", inline=False)
    embed.add_field(name="`!admin_season_reset`", value="Löst den monatlichen Season-Reset manuell aus. **SEHR VORSICHTIG VERWENDEN!**", inline=False)
    embed.add_field(name="`!admin_hilfe` oder `!admin_help`", value="Zeigt diese Hilfe-Übersicht an.", inline=False)
    await ctx.send(embed=embed)





# --- Monatlicher Reset Task & Logik ---
# In der Sektion --- Monatlicher Reset Task & Logik ---
async def perform_monthly_season_reset(ctx=None):
    """Hauptlogik für den monatlichen Season-Reset."""
    backup_path = None # Diese Zeile hinzufügen
    log_channel = bot.get_channel(MONTHLY_RESET_LOG_CHANNEL_ID)
    
    async def send_log(message_content, is_embed=False):
        """Hilfsfunktion zum Senden von Log-Nachrichten."""
        # Log in die Konsole
        if not is_embed:
            print(f"[RESET-LOG] {message_content}")
        else:
            print(f"[RESET-LOG] Sende Embed: {message_content.title}")

        # Sende an den Admin, der den Befehl ausgelöst hat
        if ctx:
            try:
                if is_embed: await ctx.send(embed=message_content)
                else: await ctx.send(message_content)
            except Exception as e:
                print(f"FEHLER beim Senden der Log-Nachricht an den Kontext: {e}")
        
        # Sende in den Log-Kanal
        if log_channel:
            try:
                if is_embed: await log_channel.send(embed=message_content)
                else: await log_channel.send(message_content)
            except Exception as e:
                print(f"FEHLER beim Senden der Log-Nachricht an den Log-Kanal: {e}")

    await send_log("➡️ **Starte monatlichen Season-Reset-Prozess...**")

    # --- Schritt 1: Finales Leaderboard des Vormonats holen und posten ---
    player_scores = await get_leaderboard_player_scores()
    player_scores_with_xp = [p for p in player_scores if p.get('xp', 0) > 0]
    
    if not player_scores_with_xp:
        await send_log("INFO: Keine Spieler mit XP im Vormonat gefunden. Das Leaderboard wird nicht gepostet.")
    else:
        # Logik zum Erstellen des Leaderboard-Embeds (wie im !leaderboard Befehl)
        leaderboard_embed = discord.Embed(title="🏆 Finale Rangliste der letzten Season", color=discord.Color.gold())
        # Hier verwenden wir die Logik aus dem !leaderboard Befehl, um die Ausgabe zu erstellen
        # Dies ist eine vereinfachte Version; für volle Paginierung müsste man mehr tun, aber für einen Log-Post reicht das oft.
        registrations = load_registrations()
        steam_to_discord_id_map = {data['steam_id']: discord_id for discord_id, data in registrations.items() if data.get('steam_id')}
        
        table_lines = []
        # ... [Hier könnte die komplette Tabellenlogik aus dem !leaderboard Befehl eingefügt werden] ...
        # Zur Vereinfachung für den Log-Post machen wir eine simple Liste:
        for rank, player_data in enumerate(player_scores_with_xp[:25], 1): # Zeige max. Top 25 im Log
            steam_id = player_data['steam_id']
            display_name = mask_steam_id(steam_id)
            discord_id = steam_to_discord_id_map.get(steam_id)
            if discord_id:
                guild = bot.get_guild(GUILD_ID) # Nutze die feste Server-ID
                if guild:
                    member = guild.get_member(int(discord_id))
                    if member: display_name = member.display_name
            table_lines.append(f"**{rank}.** {display_name} - **{player_data['xp']:.0f} XP**")

        leaderboard_embed.description = "\n".join(table_lines)
        await send_log(leaderboard_embed, is_embed=True)
    await send_log("Schritt 1/5: Finales Leaderboard analysiert und gepostet.")

    # --- Schritt 2: Neue Ziel_Max_XP berechnen ---
    top_players_xp = [p['xp'] for p in player_scores[:XP_SCALING_TOP_PLAYERS_AVERAGE]]
    if not top_players_xp:
        await send_log("❌ **FEHLER:** Keine Spielerdaten für XP-Skalierung gefunden. Reset wird abgebrochen.")
        return
     
    # Berechne die Ziel-XP basierend auf der Spielerleistung
    average_top_xp = mean(top_players_xp)
    calculated_ziel_max_xp = average_top_xp * XP_SCALING_FACTOR_K

    # NEU: Stelle sicher, dass die Ziel-XP nicht unter das definierte Minimum fällt
    ziel_max_xp = max(calculated_ziel_max_xp, XP_MINIMUM)
    
    # Erstelle die Log-Nachricht und füge einen Hinweis hinzu, falls das Minimum verwendet wurde
    log_message = f"Schritt 2/5: Neue Ziel-Max-XP berechnet: **{ziel_max_xp:.0f} XP**."
    if ziel_max_xp == XP_MINIMUM and calculated_ziel_max_xp < XP_MINIMUM:
        log_message += f"\n*(INFO: Der berechnete Wert von {calculated_ziel_max_xp:.0f} XP lag unter dem Minimum von {XP_MINIMUM} XP und wurde angehoben.)*"

    await send_log(log_message)

    # --- Schritt 3 & 4 & 5 in einem Try-Block, um bei Fehlern sauber abzubrechen ---
    try:
        # Neue Einstellungsdatei vorbereiten
        now = datetime.datetime.now()
        template_filename = now.strftime("%m_%Y.json")
        template_filepath = os.path.join(MONTHLY_TEMPLATE_SETTINGS_PATH, template_filename)
        
        if not os.path.exists(template_filepath):
            await send_log(f"❌ **FEHLER:** Template-Datei nicht gefunden: `{template_filepath}`. Reset abgebrochen.")
            return
        
        with open(template_filepath, 'r', encoding='utf-8') as f: new_settings_data = json.load(f)
        
        template_levels = new_settings_data.get("levels", [])
        if len(template_levels) != len(STATIC_XP_LEVEL_DURATIONS_PROPORTIONS):
            await send_log(f"❌ **FEHLER:** Template-Datei hat nicht die erwartete Anzahl von {len(STATIC_XP_LEVEL_DURATIONS_PROPORTIONS)} Leveln. Reset abgebrochen.")
            return
            
        new_levels = calculate_new_xp_levels(ziel_max_xp, template_levels)
        new_settings_data["levels"] = new_levels
        await send_log("Schritt 3/5: Neue XP-Schwellenwerte berechnet.")

        # Premium-Liste generieren
        registrations = load_registrations()
        active_premium_steam_ids = [data['steam_id'] for data in registrations.values() if data.get('active_on_discord') and data.get('steam_id')]
        new_settings_data["playerPremiumList"] = active_premium_steam_ids
        
        # WICHTIG: BACKUP der alten Datei erstellen, bevor überschrieben wird
        backup_path = ACTIVE_SEASON_SETTINGS_FILE + f".bak_{now.strftime('%Y%m%d_%H%M%S')}"
        if os.path.exists(ACTIVE_SEASON_SETTINGS_FILE):
            os.rename(ACTIVE_SEASON_SETTINGS_FILE, backup_path)
            await send_log(f"INFO: Backup der alten Einstellungsdatei erstellt: `{backup_path}`")

        # Aktive Einstellungsdatei überschreiben
        _save_dayz_premium_json(new_settings_data)
        await send_log("Schritt 4/5: Aktive Season-Datei mit neuen Daten überschrieben.")

        # Spielerdaten zurücksetzen
        reset_count, error_count = 0, 0
        reset_data = {"experience": 0.0, "claimedFreeRewards": [], "claimedPremiumRewards": []}
        for filename in os.listdir(PLAYER_DATA_PATH):
            if filename.endswith(".json"):
                filepath = os.path.join(PLAYER_DATA_PATH, filename)
                try:
                    with open(filepath, 'r+', encoding='utf-8') as f:
                        player_data = json.load(f)
                        player_data.update(reset_data)
                        f.seek(0); f.truncate()
                        json.dump(player_data, f, indent=4)
                    reset_count += 1
                except Exception as e:
                    print(f"Fehler beim Reset der Spielerdatei {filepath}: {e}")
                    error_count += 1
        await send_log(f"Schritt 5/5: Spielerdaten zurückgesetzt: {reset_count} erfolgreich, {error_count} Fehler.")
        
        final_embed = discord.Embed(title="✅ Season-Reset Abgeschlossen!", color=discord.Color.green())
        final_embed.description = f"Die neue Season wurde erfolgreich gestartet.\nNeue maximale XP-Stufe: **{ziel_max_xp:.0f} XP**\n{reset_count} Spieler-Profile zurückgesetzt."
        await send_log(final_embed, is_embed=True)

    except Exception as e:
        await send_log(f"❌ **FATALER FEHLER** während des Reset-Prozesses: {e}. Der Prozess wurde möglicherweise nicht vollständig abgeschlossen. Bitte manuell prüfen! Ein Backup der alten Einstellungsdatei wurde eventuell unter `{backup_path}` erstellt.")

@tasks.loop(time=datetime.time(hour=0, minute=5)) # tzinfo entfernt, um lokale Serverzeit zu nutzen
async def scheduled_monthly_reset():
    # now wird jetzt auch ohne UTC-Angabe geholt, um konsistent zu sein
    now = datetime.datetime.now() 
    if now.day == 1:
        print(f"[{now}] Es ist der 1. des Monats (lokale Serverzeit). Automatischer Season-Reset wird ausgelöst...")
        await perform_monthly_season_reset()

# --- Starte den Bot ---
if __name__ == "__main__":
    if not os.path.exists(REGISTRATIONS_FILE):
        save_registrations({})
    bot.run(BOT_TOKEN)
