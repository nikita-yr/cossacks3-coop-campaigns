"""Build the CoopCampaigns mod files from the vanilla game data.

Run from anywhere:  python build.py [--base <other mod folder>]
Re-run after a game update or after installing mods/DLC with new campaigns.

--base: build on top of another mod that replaces the same scripts (e.g. Renaissance,
        workshop id 3398700006). Its versions of the scripts are patched instead of
        vanilla, and with Renaissance the online save/resume also keeps coop control.
        CoopCampaigns must then be loaded after that mod.

Produces:
  data/game/var/battles.cfg                       vanilla battles + one coop entry per campaign mission
  data/scripts/common.inc/initmaphistoricalbattle.inc   vanilla script + coop branch
"""
import os
import re
import sys

BASE = None
MOD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_DIR = os.path.dirname(os.path.dirname(MOD_DIR))
VANILLA = os.path.join(GAME_DIR, "data")
CRLF = "\r\n"
PREFIX = "      [*] = ;"

# Selection ring colors of the other players in a coop mission, by the player's lobby color
# (mod 8). The room shows each player's color flag in exactly this color.
COOP_RING_COLORS = [(1, 0.25, 0.25), (0.3, 0.55, 1), (0.3, 1, 0.4), (1, 0.9, 0.25),
                    (0.3, 1, 1), (1, 0.4, 1), (1, 0.6, 0.2), (1, 1, 1)]

# Campaigns that make no sense in coop (tutorials).
SKIP_CAMPAIGNS = {"tutcam"}
MAX_PER_TEAM = 4


def read(path):
    with open(path, "r", encoding="cp1251", newline="") as f:
        return f.read().replace("\r\n", "\n")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="cp1251", newline="") as f:
        f.write(text.replace("\n", CRLF))
    print("written:", os.path.relpath(path, GAME_DIR))


def parse_missions(campaigns_cfg):
    """Yield (campaign dict, mission dict) using the fixed indentation of campaigns.cfg."""
    camp, mis = None, None
    for line in campaigns_cfg.split("\n"):
        m = re.match(r"^( +)(\w+) = (.*)$", line)
        if not m:
            continue
        indent, key, value = len(m.group(1)), m.group(2), m.group(3).strip()
        if indent == 6:  # campaign level
            if key == "Name":
                camp = {}
            camp[key] = value
        elif indent == 12:  # mission level
            if key == "Name":
                if mis:
                    yield mis_camp, mis
                mis, mis_camp = {}, camp
            mis[key] = value
    if mis:
        yield mis_camp, mis


def team_block(team, mission, slot_offset):
    out = [f"         {team} : struct.begin", "            PlayersCounts : struct.begin"]
    for count in range(1, MAX_PER_TEAM + 1):
        out += ["               [*] : struct.begin", f"                  Count = {count}",
                "                  PosList : struct.begin"]
        for _ in range(count):
            # Every human controls mission player index 0, so all labels point to it.
            out += ["                     [*] : struct.begin",
                    f"                        LocaleName = {mission}.player0",
                    "                        X = 0", "                        Y = 0",
                    "                     struct.end"]
        out += ["                  struct.end", "               struct.end"]
    out += ["            struct.end", "         struct.end"]
    return out


def coop_entry(camp, mis):
    name = mis["Name"]
    out = ["   [*] : struct.begin",
           f"      Name = coop_{name}",
           "      Coop = True",
           f"      Campaign = {camp.get('Name', '')}",
           f"      CampaignLocaleName = {camp.get('LocaleName', '')}",
           f"      LocaleName = {mis.get('LocaleName', name + '.name')}",
           f"      LocaleDescr = {mis.get('LocaleDescr', name + '.description')}",
           f"      LocalePath = {camp.get('LocalePath', '')}",
           "      Preview = ",
           f"      MapPath = {mis['MapPath']}",
           f"      MaxPlayers = {MAX_PER_TEAM * 2}",
           "      LocalePositions = missionplayers",
           "      LocalePositionsPath = .\\data\\locale\\%lang%\\missions\\missionplayers.lng",
           "      Positions : struct.begin"]
    out += team_block("Team1", name, 0) + team_block("Team2", name, 4)
    out += ["      struct.end", "   struct.end"]
    return out


def camp_locale(campaigns):
    m = re.search(r"LocalePath = (.*)", campaigns)
    return m.group(1).strip() if m else ""


def build_battles():
    battles = read(os.path.join(VANILLA, "game", "var", "battles.cfg")).rstrip()
    if not battles.endswith("section.end"):
        sys.exit("battles.cfg: unexpected format")
    body = battles[: -len("section.end")].rstrip("\n")
    campaigns = read(os.path.join(VANILLA, "game", "var", "campaigns.cfg"))
    entries, count = [], 0
    # pseudo-campaign of the coop room: its "missions" are the coop saves of the profile
    entries += coop_entry({"Name": "coopsaves", "LocaleName": "", "LocalePath": camp_locale(campaigns)},
                          {"Name": "saves", "LocaleName": "", "LocaleDescr": "", "MapPath": ""})
    missions = list(parse_missions(campaigns))
    missions.sort(key=lambda cm: bool(cm[0].get("RequireDLC", "").strip()))  # stable: keeps cfg order
    for camp, mis in missions:
        if camp.get("Name") in SKIP_CAMPAIGNS or "MapPath" not in mis:
            continue
        entries += coop_entry(camp, mis)
        count += 1
    write(os.path.join(MOD_DIR, "data", "game", "var", "battles.cfg"),
          body + "\n" + "\n".join(entries) + "\nsection.end\n")
    print(f"coop missions added: {count}")


# (anchor in vanilla code, replacement). Each anchor must occur exactly once.
PATCHES = [
    ("_misc_ResetProgressPlayer;\n\nCreatePlayers;",
     """// CoopCampaigns: a battles.cfg entry with Coop = True is a campaign mission played
// by several humans who all control mission player 0 (the campaign's human player).
function CoopIsCoopBattle : Boolean;
begin
   Result := False;
   if (not gMap.bbattle) then
   exit;
   var pBattles : Integer = _parser_ParserBattles(False);
   if (pBattles=0) then
   exit;
   var pBattle : Integer = ParserSelectByHandleByIndex(pBattles, gMap.battleind);
   if (pBattle<>0) then
   Result := ParserGetBoolValueByKeyByHandle(pBattle, 'Coop');
end;

var bCoop : Boolean = CoopIsCoopBattle;
if (bCoop) then
begin
   Log('CoopCampaigns: coop mission '+gMap.battlemap);
   var pCoopEntry : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
   var coopMis : String = StrReplace(ParserGetValueByKeyByHandle(pCoopEntry, 'Name'), 'coop_', '');
   gScenario.missname := coopMis;
   gScenario.campname := ParserGetValueByKeyByHandle(pCoopEntry, 'Campaign');
   // selection rings of the other players: color by lanid (the lobby color is replaced below)
   var pCoopRing : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopRing=0) then
   pCoopRing := ParserCreate('coopcampaigns');
   ParserSetIntValueByKeyByHandle(pCoopRing, 'selon', 0);
   var k : Integer;
   for k:=0 to gc_MaxPlayerCount-1 do
   begin
      ParserSetValueByKeyByHandle(pCoopRing, 'sel'+IntToStr(k), '');
      if (gMap.players[k].lanid<>0) then
      ParserSetIntValueByKeyByHandle(pCoopRing, 'ring'+IntToStr(gMap.players[k].lanid), gMap.players[k].color mod 8);
   end;
   for k:=0 to gc_MaxPlayerCount-1 do
   begin
      // lobby slots are only nominal here: the mission's own players with their own colors,
      // names and no lobby teams (diplomacy comes from the mission)
      gMap.players[k].color := k;
      gMap.players[k].team := 0;
      if (k>0) then
      begin
         var coopName : String = GetLocaleTableListItemByID('missionplayers', coopMis+'.player'+IntToStr(k));
         if (coopName='') then
         begin
            var namekey : String = gScenario.players[k].name;
            if (namekey<>'') then
            coopName := GetLocaleTableListItemByID(gScenario.settings.langtable, namekey);
            if (coopName='') then
            coopName := namekey;
         end;
         // lanid stays: the network still tracks the human whose lobby slot this is
         gMap.players[k].name := coopName;
      end;
      gMap.players[k].bexists := (k=0) or (gMap.players[k].name<>'') or (gPlayer[k].counter.farmused>0);
   end;
end;

_misc_ResetProgressPlayer;

CreatePlayers;"""),
    # keep the mission's own diplomacy (OnLoadFull re-applies gPlayer[].enemyplmask from the map)
    ("for i:=0 to gc_MaxPlayerCount-1 do\nbegin\n   gPlayer[i].enemyplmask := 0;",
     "if (not bCoop) then\nfor i:=0 to gc_MaxPlayerCount-1 do\nbegin\n   gPlayer[i].enemyplmask := 0;"),
    ("if (not bPlayerSet) then",
     "if (bCoop) then\nbegin\n   _control_SetPlayer(0);\n   bPlayerSet := True;\nend;\n\nif (not bPlayerSet) then"),
    ("   gScenario.difficulty := gc_player_difficulty_impossible;",
     """   gScenario.difficulty := gc_player_difficulty_impossible;
   if (bCoop) then
   begin
      // chosen by the host in the room (synced in gMap, stamped on every lobby slot):
      // the same on every PC, unlike the local campaign setting
      var coopDiff : Integer = gc_player_difficulty_easy;
      for i:=gc_MaxPlayerCount-1 downto 0 do
      if (gMap.players[i].lanid<>0) then
      coopDiff := gMap.players[i].aidifficulty;
      coopDiff := _misc_ClampInt(coopDiff, gc_player_difficulty_easy, gc_player_difficulty_veryhard);
      Log('CoopCampaigns: difficulty '+IntToStr(coopDiff));
      for i:=0 to gc_MaxPlayerCount-1 do
      gPlayer[i].difficulty := coopDiff;
      gScenario.difficulty := coopDiff;
   end;"""),
    ("   for i:=0 to gc_MaxPlayerCount-1 do\n   gPlayer[i].team := gMap.players[i].team;",
     "   if (not bCoop) then\n   for i:=0 to gc_MaxPlayerCount-1 do\n   gPlayer[i].team := gMap.players[i].team;"),
]


def base_file(*rel):
    """Script from the --base mod if it has one, else vanilla."""
    if BASE:
        path = os.path.join(BASE, "data", *rel)
        if os.path.exists(path):
            return path
    return os.path.join(VANILLA, *rel)


def patch_inc(rel, patches):
    src = read(base_file(*rel))
    head, code, tail = [], [], []
    for line in src.split("\n"):
        if line.startswith(PREFIX):
            code.append(line[len(PREFIX):])
        elif code:
            tail.append(line)
        else:
            head.append(line)
    text = "\n".join(code)
    for anchor, repl in patches:
        n = text.count(anchor)
        if n != 1:
            sys.exit(f"{rel[-1]}: anchor found {n} times, game/mod update? -> {anchor[:50]!r}")
        text = text.replace(anchor, repl)
    out = head + [PREFIX + l for l in text.split("\n")] + tail
    write(os.path.join(MOD_DIR, "data", *rel), "\n".join(out))


# Renaissance online resume gives each peer its saved slot; in coop everyone must get player 0 back.
RESUME_PATCH = [("_resume_AfterLoad;", """_resume_AfterLoad;
// CoopCampaigns: after an online resume of a coop mission every human controls player 0 again
if (gOnlineResumeStage=5) and (gOnlineResumeDidload) and (gMap.bbattle) then
begin
   var pCoopBattles : Integer = _parser_ParserBattles(False);
   var pCoopBattle : Integer;
   if (pCoopBattles<>0) then
   pCoopBattle := ParserSelectByHandleByIndex(pCoopBattles, gMap.battleind);
   if (pCoopBattle<>0) and (ParserGetBoolValueByKeyByHandle(pCoopBattle, 'Coop')) and (not gbool_gui_bspectator) then
   begin
      Log('CoopCampaigns: resume, control player 0');
      _control_SetPlayer(0);
   end;
end;""")]


# Main menu button text per game language. Each game language uses its own code page (see
# data\locale\lang.loc fonts), so non-ASCII letters are written as #NNN char codes in that code page.
BUTTON_TEXT = {
    "en": ("Co-op", "cp1252"),
    "fr": ("Coopération", "cp1252"),
    "de": ("Koop", "cp1252"),
    "es": ("Cooperativo", "cp1252"),
    "it": ("Cooperativa", "cp1252"),
    "po": ("Cooperativo", "cp1252"),
    "pl": ("Kooperacja", "cp1250"),
    "cs": ("Kooperace", "cp1250"),
    "ru": ("Кооператив", "cp1251"),
    "uk": ("Кооператив", "cp1251"),
    "tu": ("Ortak Oyun", "cp1254"),
}


def pas_string(text, codepage):
    """Pascal string expression with non-ASCII letters as #NNN codes of the given code page."""
    parts, run = [], ""
    for ch in text:
        if ord(ch) < 128 and ch != "'":
            run += ch
            continue
        if run:
            parts.append("'" + run + "'")
            run = ""
        parts.append("#" + str(ch.encode(codepage)[0]))
    if run:
        parts.append("'" + run + "'")
    return "+".join(parts)


TEXTS = {
    "saves": {
        "en": "Saved games", "fr": "Parties sauvegardées", "de": "Gespeicherte Spiele",
        "es": "Partidas guardadas", "it": "Partite salvate", "po": "Jogos salvos",
        "pl": "Zapisane gry", "cs": "Uložené hry", "ru": "Сохранённые игры",
        "uk": "Збережені ігри", "tu": "Kayıtlı oyunlar"},
    "loadsave": {
        "en": "Load save", "fr": "Charger", "de": "Spielstand laden", "es": "Cargar partida",
        "it": "Carica partita", "po": "Carregar jogo", "pl": "Wczytaj zapis", "cs": "Načíst hru",
        "ru": "Загрузить сохранение", "uk": "Завантажити збереження", "tu": "Kayıt yükle"},
    "tocampaigns": {
        "en": "Campaigns", "fr": "Campagnes", "de": "Kampagnen", "es": "Campañas",
        "it": "Campagne", "po": "Campanhas", "pl": "Kampanie", "cs": "Kampaně",
        "ru": "К кампаниям", "uk": "До кампаній", "tu": "Seferler"},
    "ready": {
        "en": "Ready", "fr": "Prêts", "de": "Bereit", "es": "Listos", "it": "Pronti", "po": "Prontos",
        "pl": "Gotowi", "cs": "Připraveni", "ru": "Готовы", "uk": "Готові",
        "tu": "Hazır"},
    "pause": {
        "en": "Pause the game first, then save.",
        "fr": "Mettez d'abord le jeu en pause, puis sauvegardez.",
        "de": "Pausiere zuerst das Spiel, dann speichere.",
        "es": "Pausa primero la partida y luego guarda.",
        "it": "Metti prima il gioco in pausa, poi salva.",
        "po": "Pause o jogo primeiro e depois salve.",
        "pl": "Najpierw zatrzymaj grę (pauza), potem zapisz.",
        "cs": "Nejprve hru pozastavte, pak uložte.",
        "ru": "Сначала поставьте игру на паузу, затем сохраните.",
        "uk": "Спочатку поставте гру на паузу, потім збережіть.",
        "tu": "Önce oyunu duraklatın, sonra kaydedin."},
    "savehint": {
        "en": "Continue a co-op game saved earlier. Every player needs this save: it is created on the PC of everyone who was in the game.",
        "fr": "Reprenez une partie coop sauvegardée. Chaque joueur doit avoir cette sauvegarde : elle est créée sur le PC de tous les joueurs de la partie.",
        "de": "Setze ein gespeichertes Koop-Spiel fort. Jeder Spieler braucht diesen Spielstand: Er wird auf dem PC aller Teilnehmer erstellt.",
        "es": "Continúa una partida cooperativa guardada. Cada jugador necesita esta partida: se crea en el PC de todos los que jugaron.",
        "it": "Continua una partita cooperativa salvata. Ogni giocatore deve avere questo salvataggio: viene creato sul PC di tutti i partecipanti.",
        "po": "Continue um jogo cooperativo salvo. Cada jogador precisa deste save: ele é criado no PC de todos que estavam no jogo.",
        "pl": "Kontynuuj zapisaną grę w kooperacji. Każdy gracz musi mieć ten zapis: tworzy się on na komputerze każdego uczestnika gry.",
        "cs": "Pokračujte v uložené kooperativní hře. Každý hráč musí mít tuto uloženou hru: vytváří se na PC všech, kdo hráli.",
        "ru": "Продолжить сохранённую кооп-игру. Сохранение должно быть у каждого игрока: оно создаётся на компьютере у всех, кто был в игре.",
        "uk": "Продовжити збережену кооп-гру. Збереження має бути в кожного гравця: воно створюється на комп'ютері в усіх, хто був у грі.",
        "tu": "Kaydedilmiş bir ortak oyuna devam edin. Her oyuncuda bu kayıt olmalı: oyundaki herkesin bilgisayarında oluşturulur."},
}


TEXTS["coop"] = {lang: text for lang, (text, cp) in BUTTON_TEXT.items()}


def localized(var, key):
    """Pascal: set var to TEXTS[key] for the current game language (English by default)."""
    lines = [f"var {var} : String = {pas_string(TEXTS[key]['en'], 'cp1252')};",
             f"var {var}Loc : String;",
             f"_profile_ConvertConfigValueToLocale(gProfile.lang, {var}Loc);",
             f"case {var}Loc of"]
    for lang, text in TEXTS[key].items():
        lines.append(f"   '{lang}' : {var} := {pas_string(text, BUTTON_TEXT[lang][1])};")
    lines.append("end;")
    return "\n".join(lines)


COOP_BUTTON_CASES = "".join(
    f"   '{lang}' : cTextCoop := {pas_string(text, cp)};\n" for lang, (text, cp) in BUTTON_TEXT.items())

# Main menu "Co-op" button: runs the normal Multiplayer flow (whatever mods made of it),
# then preselects a historical-battle room and the first coop mission.
COOP_TAG = "const cTagCoop = 1150;"

SHOW_MENU_PATCH = [
    ("const cTagCredits = 111;", "const cTagCredits = 111;\n" + COOP_TAG),
    ("elmHnd := ShowButton('brandommap'", """var cTextCoop : String = 'Co-op';
var coopLocale : String;
_profile_ConvertConfigValueToLocale(gProfile.lang, coopLocale);
case coopLocale of
""" + COOP_BUTTON_CASES + """end;
elmHnd := ShowButton('bcoop', elmHnd, elmLeftFrame, cbtnbigmat, cTextCoop, cmargin2, cTagCoop, IsEngine);
SetGUIElementUseUserColor(elmHnd, True);
SetGUIElementUserColor(elmHnd, 1, 0.7, 0.5, 1);
SetGUIElementColor(GetGUIElementIndexByNameParent('txtbtn', elmHnd), 1, 0.9, 0.7, 1);
// the extra button must not push Exit off the screen: take its height from the gap above Exit
var coopExitMargin : Integer = cmargin2+cMarginAdd*2-(GetGUIElementHeight(elmHnd)+cmargin2);
if (coopExitMargin<cmargin2) then
coopExitMargin := cmargin2;
elmHnd := ShowButton('brandommap'"""),
    ("cmargin2+cMarginAdd*2, cTagExit", "coopExitMargin, cTagExit"),
]


def event_menu_patch(renaissance):
    if renaissance:
        room_mode = "         gOnlineResumeCreateMode := 1; // room type: historical battle\n"
    else:
        # vanilla keeps this flag until the room is created
        room_mode = "         gInternetShell.bhistoricalbattle := True; // room type: historical battle\n"
    return [
        ("const cTagCredits = 111;", "const cTagCredits = 111;\n" + COOP_TAG),
        ("      cTagMultiplayer : begin", """      cTagCoop : begin
         _gui_SendTagToState('EventMainMenu', cTagMultiplayer);
""" + room_mode + """         // the historical battle room picks a coop mission when it opens
         var pCoopIntent : Integer = ParserSelectByKey('coopcampaigns');
         if (pCoopIntent=0) then
         pCoopIntent := ParserCreate('coopcampaigns');
         ParserSetIntValueByKeyByHandle(pCoopIntent, 'intent', 1);
         // the lobby creates the coop room by itself right after login
         ParserSetIntValueByKeyByHandle(pCoopIntent, 'autocreate', 1);
      end;
      cTagMultiplayer : begin
         if (ParserSelectByKey('coopcampaigns')<>0) then
         begin
            ParserSetIntValueByKeyByHandle(ParserSelectByKey('coopcampaigns'), 'intent', 0);
            ParserSetIntValueByKeyByHandle(ParserSelectByKey('coopcampaigns'), 'autocreate', 0);
            ParserSetIntValueByKeyByHandle(ParserSelectByKey('coopcampaigns'), 'room', 0);
         end;"""),
    ]


SHOW_BATTLE_PATCH = [
    ("if (IsLanPublicServerMode) and (not _net_IsOnline) then", """// CoopCampaigns: coop room state
var pCoopBattles : Integer = _parser_ParserBattles(False);
var pCoopIntent : Integer = ParserSelectByKey('coopcampaigns');
if (pCoopIntent<>0) and (ParserGetIntValueByKeyByHandle(pCoopIntent, 'intent')=1) then
begin
   // opened from the main menu Co-op button: this room stays a coop room until it is left
   ParserSetIntValueByKeyByHandle(pCoopIntent, 'intent', 0);
   ParserSetIntValueByKeyByHandle(pCoopIntent, 'room', 1);
end;
var pCoopCur : Integer = ParserSelectByHandleByIndex(pCoopBattles, gMap.battleind);
if (pCoopIntent<>0) and (not bClient) and (ParserGetIntValueByKeyByHandle(pCoopIntent, 'room')=1)
and ((pCoopCur=0) or (not ParserGetBoolValueByKeyByHandle(pCoopCur, 'Coop'))) then
begin
   // coop room showing a normal battle (fresh room or reset settings): switch to the first coop mission
   var ci : Integer;
   for ci:=0 to ParserGetCountByHandle(pCoopBattles)-1 do
   if ParserGetBoolValueByKeyByHandle(ParserSelectByHandleByIndex(pCoopBattles, ci), 'Coop') and IsFileExists(ParserGetValueByKeyByHandle(ParserSelectByHandleByIndex(pCoopBattles, ci), 'MapPath')) then
   begin
      gMap.battleind := ci;
      gbool_gui_senddatasyncparser := True;
      break;
   end;
end;
var pCoopSel : Integer = ParserSelectByHandleByIndex(pCoopBattles, gMap.battleind);
var bCoop : Boolean = (pCoopSel<>0) and ParserGetBoolValueByKeyByHandle(pCoopSel, 'Coop');
var coopCampaign : String;
if (bCoop) then
coopCampaign := ParserGetValueByKeyByHandle(pCoopSel, 'Campaign');

if (IsLanPublicServerMode) and (not _net_IsOnline) then"""),
    ("   if not bTeam1 or not bTeam2 then\n   bAllowNextStage := False;\nend;",
     """   if not bTeam1 or not bTeam2 then
   bAllowNextStage := False;
   if (bCoop) then
   begin
      // everyone controls the campaign nation: teams are assigned automatically on start
      bTeamUnknown := False;
      bTeam1 := True;
      bTeam2 := True;
      bAllowNextStage := True;
      bAllowReady := True;
   end;
end;"""),
    ("      var mapPath : String = ParserGetValueByKeyByHandle(pBattle, 'MapPath');",
     """      var mapPath : String = ParserGetValueByKeyByHandle(pBattle, 'MapPath');
      // coop room lists the missions of the selected campaign, a normal room only battles
      var bEntryCoop : Boolean = ParserGetBoolValueByKeyByHandle(pBattle, 'Coop');
      var bEntryShown : Boolean = (bEntryCoop=bCoop) and ((not bEntryCoop) or ((ParserGetValueByKeyByHandle(pBattle, 'Campaign')=coopCampaign) and IsFileExists(mapPath)));"""),
    ("         GUIListBoxAddItem(elmComboChooseMap, locale, i)",
     "         if (bEntryShown) then\n         GUIListBoxAddItem(elmComboChooseMap, locale, i)"),
    ("SetGUIListBoxItemIndexSilent(elmComboChooseMap, gMap.battleind);",
     "SetGUIListBoxItemIndexSilent(elmComboChooseMap, GetGUIListBoxItemIndexOfTag(elmComboChooseMap, gMap.battleind));"),
    ("var elmPreviewHnd : Integer = _gui_CreateSkinWindow('map_preview_container', elmMain, gc_halParentLeft, gc_valParentTop, 674-cAddOffsetX+cAddOffsetL, 57+GetGUIElementHeight(elmHnd), 283+cAddOffsetX, 283-29, 1, bupdate);",
     """var elmPreviewHnd : Integer = _gui_CreateSkinWindow('map_preview_container', elmMain, gc_halParentLeft, gc_valParentTop, 674-cAddOffsetX+cAddOffsetL, 57+GetGUIElementHeight(elmHnd), 283+cAddOffsetX, 283-29, 1, bupdate);
// CoopCampaigns: coop layout of the right column, top to bottom:
//   campaign chooser (in place of the battle chooser), mission chooser, description.
// Combobox item tags are battles.cfg indices, like the battle chooser.
""" + localized("cTextCoopSaves", "saves") + """
procedure CoopFitText(var text : String; maxw : Integer);
begin
   // cut long names with "..." so they do not run under the combobox arrow
   if (_gui_GetFontTextWidth(text, gc_font_serif_12)>maxw) then
   begin
      var cut : String = text+'...';
      while (_gui_GetFontTextWidth(cut, gc_font_serif_12)>maxw) and (StrLength(text)>4) do
      begin
         text := SubStr(text, 1, StrLength(text)-1);
         cut := text+'...';
      end;
      text := cut;
   end;
end;

var coopDescrOff : Integer;
var elmCoopOld : Integer;
if (bCoop) then
begin
   coopDescrOff := 30;
   var bCoopEdit : Boolean = (bServer or bOffline) and (gMap.battlestage=0);
   SetGUIElementVisible(elmComboChooseMap, False);
   var elmComboCamp : Integer = _gui_CreateComboBox('campchooser', elmHnd, count, 0, gc_halParentLeft, gc_valParentTop, 3, 3, GetGUIElementWidth(elmHnd)-6, gc_halLeft, gc_valMiddle, 5, 0, gc_font_serif_12, True, eventstate, bupdate, True);
   var elmComboMis : Integer = _gui_CreateComboBox('missionchooser', elmPreviewHnd, count, 0, gc_halParentLeft, gc_valParentTop, 3, 3, GetGUIElementWidth(elmPreviewHnd)-6, gc_halLeft, gc_valMiddle, 5, 0, gc_font_serif_12, True, eventstate, bupdate, True);
   GUIListBoxClearSilent(elmComboCamp);
   GUIListBoxClearSilent(elmComboMis);
   SetGUIElementEnabled(elmComboCamp, gMap.battlestage=0);
   SetGUIElementEnabled(elmComboMis, gMap.battlestage=0);
   SetGUIAllowEvents(elmComboCamp, bCoopEdit, False, False);
   SetGUIAllowEvents(elmComboMis, bCoopEdit, False, False);
   SetGUIElementVisible(GetGUIElementIndexByNameParent('btn', elmComboCamp), bCoopEdit);
   SetGUIElementVisible(GetGUIElementIndexByNameParent('btn', elmComboMis), bCoopEdit);
   var campMaxW : Integer = GetGUIElementWidth(elmComboCamp)-34;
   var misMaxW : Integer = GetGUIElementWidth(elmComboMis)-34;
   var coopSeen : String;
   var coopSelCamp, coopSelMis : Integer;
   var ci : Integer;
   for ci:=0 to count-1 do
   begin
      var pB : Integer = ParserSelectByHandleByIndex(pBattles, ci);
      var campName : String = ParserGetValueByKeyByHandle(pB, 'Campaign');
      if ParserGetBoolValueByKeyByHandle(pB, 'Coop') and ((campName='coopsaves') or IsFileExists(ParserGetValueByKeyByHandle(pB, 'MapPath'))) then
      begin
         if (not StrExists(coopSeen, '|'+campName+'|')) then
         begin
            coopSeen := coopSeen+'|'+campName+'|';
            var campText : String = GetLocaleTableListItemByID('missions', ParserGetValueByKeyByHandle(pB, 'CampaignLocaleName'));
            if (campName='coopsaves') then
            campText := cTextCoopSaves
            else
            if (campText='') then
            campText := campName;
            CoopFitText(campText, campMaxW);
            GUIListBoxAddItem(elmComboCamp, campText, ci);
            if (campName=coopCampaign) then
            coopSelCamp := GetGUIListBoxItemsCount(elmComboCamp)-1;
         end;
         if (campName=coopCampaign) and (campName<>'coopsaves') then
         begin
            var misText : String = GetLocaleTableListItemByID('missions', ParserGetValueByKeyByHandle(pB, 'LocaleName'));
            if (misText='') then
            misText := ParserGetValueByKeyByHandle(pB, 'Name');
            CoopFitText(misText, misMaxW);
            GUIListBoxAddItem(elmComboMis, misText, ci);
            if (ci=gMap.battleind) then
            coopSelMis := GetGUIListBoxItemsCount(elmComboMis)-1;
         end;
      end;
   end;
   if (coopCampaign='coopsaves') then
   begin
      // all saves of this profile, coop saves first; item tag -(save index+1)
      UserProfileRefreshSavesList;
      var si : Integer;
      for si:=0 to UserGetProfileSavesCount-1 do
      begin
         var saveName : String = UserGetProfileSaveByIndex(si);
         var bCoopFile : Boolean = (SubStr(saveName, 1, 5)='coop_');
         begin
            if (bCoopEdit) and (SubStr(gMap.battlemap, 1, 9)<>'coopsave:') then
            begin
               gMap.battlemap := 'coopsave:'+saveName;
               gbool_gui_senddatasyncparser := True;
            end;
            var saveText : String = saveName;
            if (bCoopFile) then
            saveText := SubStr(saveName, 6, StrLength(saveName)-5);
            CoopFitText(saveText, misMaxW);
            GUIListBoxAddItem(elmComboMis, saveText, -(si+1));
            if (gMap.battlemap='coopsave:'+saveName) then
            coopSelMis := GetGUIListBoxItemsCount(elmComboMis)-1;
         end;
      end;
      if (GetGUIListBoxItemsCount(elmComboMis)=0) then
      GUIListBoxAddItem(elmComboMis, '-', -999999);

   end;
   SetGUIListBoxItemIndexSilent(elmComboCamp, coopSelCamp);
   SetGUIListBoxItemIndexSilent(elmComboMis, coopSelMis);
end
else
begin
   // a normal room after a coop one: back to the plain battle chooser
   SetGUIElementVisible(elmComboChooseMap, True);
   elmCoopOld := GetGUIElementIndexByNameParent('campchooser', elmHnd);
   if (elmCoopOld<>0) then
   RemoveGUIElement(elmCoopOld);
   elmCoopOld := GetGUIElementIndexByNameParent('missionchooser', elmPreviewHnd);
   if (elmCoopOld<>0) then
   RemoveGUIElement(elmCoopOld);
end;"""),
    ("var elmDescriptionScroller : Integer = _gui_CreateScrollLayer(", """// CoopCampaigns: text box height in whole lines with a margin to the frame, so no half line shows
var coopTextH : Integer;
if (bCoop) then
begin
   var coopLine : String = 'A';
   var coopLineH : Integer = _gui_GetFontTextHeight(coopLine, gc_font_serif_11);
   coopTextH := GetGUIElementHeight(descriptionparent)-coopDescrOff-12;
   if (coopLineH>0) then
   coopTextH := (coopTextH div coopLineH)*coopLineH;
end;
var elmDescriptionScroller : Integer = _gui_CreateScrollLayer("""),
    ("descriptionparent, gc_halParentLeft, gc_valParentTop, 0, 2, GetGUIElementWidth(elmHnd), GetGUIElementHeight(elmHnd)-2,",
     "descriptionparent, gc_halParentLeft, gc_valParentTop, 0, 2+coopDescrOff, GetGUIElementWidth(elmHnd), _misc_SwitchInt(GetGUIElementHeight(elmHnd)-2, coopTextH, bCoop),"),
    # the scrollbar is placed inside the (already shifted) text layer: in coop fit it to the
    # box the text is really in (the preview box, shorter than the description box)
    ("var bNeedScroll : Boolean = descrheight>GetGUIElementHeight(elmHnd);",
     "var bNeedScroll : Boolean = descrheight>_misc_SwitchInt(GetGUIElementHeight(elmHnd), coopTextH, bCoop);"),
    ("gc_halParentRightWidth, gc_valParentTop, 0, 20, 0, GetGUIElementHeight(elmHnd), bNeedScroll);",
     "gc_halParentRightWidth, gc_valParentTop, 0, 20, 0, _misc_SwitchInt(GetGUIElementHeight(elmHnd), coopTextH, bCoop), bNeedScroll);"),
    ("if (bOnline and bServer and (gMap.battlestage<>1)) then\nbegin\n   tagstagebtn := cTagGoPickPositions;",
     """// CoopCampaigns: no position stage, the host starts directly (also alone)
if (bCoop and bOnline and bServer) then
begin
   tagstagebtn := cTagStartGame;
   text := GetLocaleTableListItemByID('gui', 'menu.btn.historicalbattle.startgame');
end
else
if (bCoop and bOnline and _net_IsClient) then
begin
   tagstagebtn := cTagReadyGame;
   text := cTextReady;
end
else
if (bOnline and bServer and (gMap.battlestage<>1)) then
begin
   tagstagebtn := cTagGoPickPositions;"""),
    ("if (gMap.battlestage=0) then\nbegin\n   SetGUIElementUserBlend(elmPosText, 0.5);",
     """if (bCoop) then
begin
   // positions and teams do not apply: everyone plays the campaign nation. The color flag
   // stays (in the middle column): it is the color of the player's selection rings in the game.
   var elmPosBox : Integer = GetGUIElementIndexByNameParent('position_container', elmMain);
   var ringX : Integer = GetGUIElementPositionX(elmPosBox)+(GetGUIElementWidth(elmPosBox) div 2)-15;
   var hi, hElm : Integer;
   for hi:=0 to gc_MaxNonSpectatorsCount-1 do
   begin
      hElm := GetGUIElementIndexByNameParent('position|'+IntToStr(hi), elmMain);
      if (hElm<>0) then SetGUIElementVisible(hElm, False);
      hElm := GetGUIElementIndexByNameParent('team|'+IntToStr(hi), elmMain);
      if (hElm<>0) then SetGUIElementVisible(hElm, False);
      hElm := GetGUIElementIndexByNameParent('color|'+IntToStr(hi), elmMain);
      if (hElm<>0) then
      begin
         SetGUIElementPositionX(hElm, ringX);
         case (gMap.players[hi].color mod 8) of
            0 : SetGUIElementUserColor(hElm, 1, 0.25, 0.25, 1);
            1 : SetGUIElementUserColor(hElm, 0.3, 0.55, 1, 1);
            2 : SetGUIElementUserColor(hElm, 0.3, 1, 0.4, 1);
            3 : SetGUIElementUserColor(hElm, 1, 0.9, 0.25, 1);
            4 : SetGUIElementUserColor(hElm, 0.3, 1, 1, 1);
            5 : SetGUIElementUserColor(hElm, 1, 0.4, 1, 1);
            6 : SetGUIElementUserColor(hElm, 1, 0.6, 0.2, 1);
            7 : SetGUIElementUserColor(hElm, 1, 1, 1, 1);
         end;
      end;
   end;
   SetGUIElementPositionX(elmColorText, ringX-4);
end;
SetGUIElementVisible(elmPosText, not bCoop);
SetGUIElementVisible(elmTeamText, not bCoop);

if (gMap.battlestage=0) then
begin
   SetGUIElementUserBlend(elmPosText, 0.5);"""),
]

EVENT_BATTLE_PATCH = [
    ("      cTagGoPickPositions : begin", """      1151 : begin
         // CoopCampaigns: "Load save" / "Campaigns" button of the coop room
         var pCoopBattles : Integer = _parser_ParserBattles(False);
         var pCoopCur : Integer = ParserSelectByHandleByIndex(pCoopBattles, gMap.battleind);
         var bToSaves : Boolean = (pCoopCur=0) or (ParserGetValueByKeyByHandle(pCoopCur, 'Campaign')<>'coopsaves');
         var ci : Integer;
         for ci:=0 to ParserGetCountByHandle(pCoopBattles)-1 do
         begin
            var pB : Integer = ParserSelectByHandleByIndex(pCoopBattles, ci);
            if ParserGetBoolValueByKeyByHandle(pB, 'Coop') then
            if ((bToSaves) and (ParserGetValueByKeyByHandle(pB, 'Campaign')='coopsaves'))
            or ((not bToSaves) and IsFileExists(ParserGetValueByKeyByHandle(pB, 'MapPath'))) then
            begin
               gMap.battleind := ci;
               gMap.battlemap := ParserGetValueByKeyByHandle(pB, 'MapPath');
               break;
            end;
         end;
         gbool_gui_senddatasyncparser := True;
         ExecuteState(showstate);
      end;
      cTagGoPickPositions : begin"""),
    ("      cTagLeaveRoom, cTagCloseRoom : begin", """      cTagLeaveRoom, cTagCloseRoom : begin
         if (ParserSelectByKey('coopcampaigns')<>0) then
         ParserSetIntValueByKeyByHandle(ParserSelectByKey('coopcampaigns'), 'room', 0);"""),
    ("      'mapchooser' : begin", """      'campchooser' : begin
         gMap.battleind := tag;
         ExecuteState(showstate);
      end;
      'missionchooser' : begin
         // tag<0: a coop save of the "Saved games" list, else a battles.cfg index
         if (tag=-999999) then
         exit;
         if (tag<0) then
         begin
            gMap.battlemap := 'coopsave:'+UserGetProfileSaveByIndex(-tag-1);
            gbool_gui_senddatasyncparser := True;
         end
         else
         gMap.battleind := tag;
         ExecuteState(showstate);
      end;
      'mapchooser' : begin"""),
    ("               // prepare gMap players order to correspond selected teams and pos",
     """               // CoopCampaigns: all humans control the campaign nation, put them in team 1
               var pCoopB : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
               if (pCoopB<>0) and ParserGetBoolValueByKeyByHandle(pCoopB, 'Coop') then
               begin
                  var ci : Integer;
                  for ci:=0 to gc_MaxPlayerCount-1 do
                  if (gMap.players[ci].lanid<>0) then
                  begin
                     gMap.players[ci].team := 1;
                     gMap.players[ci].cid := gc_MaxCountryCount;
                  end;
               end;
               // prepare gMap players order to correspond selected teams and pos"""),
]


# After login the multiplayer lobby opens; for the Co-op button open the create-room dialog at once
# (the dialog shows "Co-op" and the room name gets the "[Coop] " prefix).
COOP_ROOM_PREFIX = "[Coop] "

SHOW_SHELL_PATCH = [("_gui_InvokeMouseMove;", """_gui_InvokeMouseMove;

// CoopCampaigns: Co-op button from the main menu -> open the coop create-room dialog right away
var pCoopAuto : Integer = ParserSelectByKey('coopcampaigns');
if (pCoopAuto<>0) and (ParserGetIntValueByKeyByHandle(pCoopAuto, 'autocreate')=1) and (gInternetShell.currentsessionid<=0) and (not gbool_modsyncparserwait) then
begin
   ParserSetIntValueByKeyByHandle(pCoopAuto, 'autocreate', 0);
   ParserSetIntValueByKeyByHandle(pCoopAuto, 'createdlg', 1);
   gInternetShell.bjoin := False;
   gInternetShell.bprivate := False;
   gInternetShell.bratingroom := False;
   gInternetShell.bhistoricalbattle := True;
   ExecuteState('ShowCreateJoinRoom');
end;""")]

# Create-room dialog in coop mode: "Co-op" header, profile name as default room name,
# stays a historical battle room even without the DLC checkbox.
SHOW_CREATE_ROOM_PATCH = [
    ("if (gInternetShell.bjoin) then\nbegin\n   elmHnd := _gui_CreateTextShadowed('thead'", """// CoopCampaigns: coop create-room dialog
var pCoopDlg : Integer = ParserSelectByKey('coopcampaigns');
var bCoopDlg : Boolean = (pCoopDlg<>0) and (ParserGetIntValueByKeyByHandle(pCoopDlg, 'createdlg')=1) and (not gInternetShell.bjoin);
if (bCoopDlg) then
begin
""" + "\n".join("   " + l for l in localized("cTextCoopHeader", "coop").split("\n")) + """
   cTextHeaderCreateRoom := cTextCoopHeader;
   gInternetShell.bhistoricalbattle := True;
   if (gamename='') then
   gamename := UserGetProfileName;
end;
if (gInternetShell.bjoin) then
begin
   elmHnd := _gui_CreateTextShadowed('thead'"""),
    ("   else\n   if (gInternetShell.bhistoricalbattle) then\n   gInternetShell.bhistoricalbattle := False;",
     "   else\n   if (gInternetShell.bhistoricalbattle) and (not bCoopDlg) then\n   gInternetShell.bhistoricalbattle := False;"),
]

# Create: prefix the room name; Cancel/Esc: drop the coop intent so the next room is a normal one.
COOP_DLG_CANCEL = """var pCoopCancel : Integer = ParserSelectByKey('coopcampaigns');
if (pCoopCancel<>0) and (ParserGetIntValueByKeyByHandle(pCoopCancel, 'createdlg')=1) then
begin
   ParserSetIntValueByKeyByHandle(pCoopCancel, 'createdlg', 0);
   ParserSetIntValueByKeyByHandle(pCoopCancel, 'intent', 0);
   gInternetShell.bhistoricalbattle := False;
end;"""

EVENT_CREATE_ROOM_PATCH = [
    ("            cEscChar : begin\n", "            cEscChar : begin\n" + "\n".join("               " + l for l in COOP_DLG_CANCEL.split("\n")) + "\n"),
    ("      gc_gui_event_tagClose, gc_gui_hotkey_btnEscape : begin\n",
     "      gc_gui_event_tagClose, gc_gui_hotkey_btnEscape : begin\n" + "\n".join("         " + l for l in COOP_DLG_CANCEL.replace("pCoopCancel", "pCoopClose").split("\n")) + "\n"),
    ("            if (gamename<>'') then\n            begin\n", """            if (gamename<>'') then
            begin
               // CoopCampaigns: coop room name always starts with the coop mark
               var pCoopCreate : Integer = ParserSelectByKey('coopcampaigns');
               if (pCoopCreate<>0) and (ParserGetIntValueByKeyByHandle(pCoopCreate, 'createdlg')=1) then
               begin
                  ParserSetIntValueByKeyByHandle(pCoopCreate, 'createdlg', 0);
                  gInternetShell.bhistoricalbattle := True;
                  if (SubStr(gamename, 1, """ + str(len(COOP_ROOM_PREFIX)) + """)<>'""" + COOP_ROOM_PREFIX + """') then
                  gamename := '""" + COOP_ROOM_PREFIX + """'+gamename;
                  Log('CoopCampaigns: coop room created: '+gamename);
               end;
"""),
]


# In-game player list: a battle shows only lobby humans; a coop mission must list the mission's
# players by their mission names, like the campaign does.
EDITOR_INFO_PATCH = [
    ("var teamsActive : array [0..gc_MaxPlayerCount] of Integer;", """// CoopCampaigns: coop mission is listed like a campaign
var bCoopInfo : Boolean;
if (gMap.bbattle) then
begin
   var pCoopInfo : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
   bCoopInfo := (pCoopInfo<>0) and ParserGetBoolValueByKeyByHandle(pCoopInfo, 'Coop');
end;
var teamsActive : array [0..gc_MaxPlayerCount] of Integer;"""),
    ("         and ((not gMap.bbattle) or (gMap.players[pl].lanid<>0)) then",
     "         and ((not gMap.bbattle) or (bCoopInfo) or (gMap.players[pl].lanid<>0)) then"),
    ("\n            if (gScenario.bexists) and (not gMap.bbattle) then",
     "\n            if (gScenario.bexists) and ((not gMap.bbattle) or (bCoopInfo)) then"),
    ("\n               if (gScenario.bexists) and (not gMap.bbattle) then",
     "\n               if (gScenario.bexists) and ((not gMap.bbattle) or (bCoopInfo)) then"),
]


SHOW_BATTLE_PATCH += [
    # coop room: one more bottom button, a bit closer together so four fit
    ("var btncount : Integer = _misc_SwitchInt(2, 3, bOnline);\nconst btnwidth = 268;",
     "var btncount : Integer = _misc_SwitchInt(2, 3, bOnline);\nvar btnwidth : Integer = 268;\n"
     "if (bCoop) then\nbegin\n   btncount := btncount+1;\n   btnwidth := 236;\nend;"),
    ("posX+btnwidth*2, posY, 0, 0, eventstate, nul, cTagCloseRoom, bupdate);",
     "posX+btnwidth*_misc_SwitchInt(2, 3, bCoop), posY, 0, 0, eventstate, nul, cTagCloseRoom, bupdate);"),
    # window title: "Co-op" instead of "Historical battle"
    ("var cTextHeader : String = GetLocaleTableListItemByID('gui', 'menu.btn.historicalbattle');",
     "var cTextHeader : String = GetLocaleTableListItemByID('gui', 'menu.btn.historicalbattle');\n"
     "if (bCoop) then\nbegin\n" + localized("cTextCoopHeader", "coop") + "\ncTextHeader := cTextCoopHeader;\nend;"),
    # bottom of the right column: "Load save" button switches the room to the coop saves
    # (and back to the campaigns)
    ("var tagstagebtn : Integer;", """// CoopCampaigns: "Load save" / "Campaigns" button, third in the bottom row
const cTagCoopSaves = 1151;
var elmCoopBtn : Integer = GetGUIElementIndexByNameParent('bcoopsaves', elmMain);
if (elmCoopBtn<>0) then
RemoveGUIElement(elmCoopBtn);
if (bCoop) then
begin
""" + localized("cTextCoopLoad", "loadsave") + "\n" + localized("cTextCoopBack", "tocampaigns") + """
   var coopBtnText : String = cTextCoopLoad;
   if (coopCampaign='coopsaves') then
   coopBtnText := cTextCoopBack;
   elmCoopBtn := _gui_CreateButton('bcoopsaves', elmMain, 'btn.medium', gc_halParentMiddle, gc_valParentBottomHeight, posX+btnwidth*2, posY, 0, 0, eventstate, nul, cTagCoopSaves, bupdate);
   _gui_CreateText('t1', elmCoopBtn, coopBtnText, gc_halParentMiddle, gc_valParentMiddle, 0, 0, 0, 0, gc_halLeft, gc_valMiddle, gc_font_serif_12, color, bupdate);
   var bCoopBtnOn : Boolean = (bServer or bOffline) and (gMap.battlestage=0);
   SetGUIElementEnabled(elmCoopBtn, bCoopBtnOn);
   SetGUIElementUserBlend(elmCoopBtn, _misc_SwitchFloat(0.7, 1, bCoopBtnOn));
end;

var tagstagebtn : Integer;"""),
    # the saves pseudo-campaign keeps the save chosen by the host in battlemap
    ("         gMap.battlemap := mapPath;",
     "         if (ParserGetValueByKeyByHandle(pBattle, 'Campaign')<>'coopsaves') then\n         gMap.battlemap := mapPath;"),
    ("activedescription := GetLocaleTableListItemByID('missions', activedescription);",
     "activedescription := GetLocaleTableListItemByID('missions', activedescription);\n"
     "if (bCoop) and (coopCampaign='coopsaves') then\nbegin\n" + localized("cTextCoopSaveHint", "savehint") +
     "\nactivedescription := cTextCoopSaveHint;\nend;"),
    # no save chosen yet: nothing to start
    ("SetGUIElementEnabled(elmHnd, benabled);",
     "if (bCoop) and (coopCampaign='coopsaves') and (SubStr(gMap.battlemap, 1, 9)<>'coopsave:') then\n"
     "benabled := False;\nSetGUIElementEnabled(elmHnd, benabled);"),
]

# Saving in a coop game: every PC saves the same paused moment under the same name
# (vanilla WriteSave/ReadSave network save, used by its multiplayer autosave).
SHOW_MENU_PATCH_INGAME = [
    ("elmHnd := ShowButton('bsavegame'", """// CoopCampaigns: the host of a coop mission may save online
var bCoopSave : Boolean;
if (_net_IsOnline) and (_net_IsServer) and (gMap.bbattle) then
begin
   var pCoopMenu : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
   bCoopSave := (pCoopMenu<>0) and ParserGetBoolValueByKeyByHandle(pCoopMenu, 'Coop');
end;
elmHnd := ShowButton('bsavegame'"""),
    ("(gPlayer[plind].victorystate=gc_player_victorystate_none) and (not _net_IsOnline));",
     "(gPlayer[plind].victorystate=gc_player_victorystate_none) and ((not _net_IsOnline) or (bCoopSave)));"),
]

MODAL_PATCH = [
    ("                     UserProfileSaveMap(gstring_gui_saveload_name);", """                     if (_net_IsOnline) then
                     begin
                        // CoopCampaigns: coop save on all PCs at the same (paused) moment
                        if (not GetProgressingPauseMode) then
                        begin
""" + "\n".join("                           " + l for l in localized("cTextCoopPause", "pause").split("\n")) + """
                           var coopEmpty : String;
                           _misc_ShowLogMessage(gc_logmessagesid_custom, cTextCoopPause, coopEmpty, False);
                        end
                        else
                        begin
                           var coopSaveName : String = gstring_gui_saveload_name;
                           if (SubStr(coopSaveName, 1, 5)<>'coop_') then
                           coopSaveName := 'coop_'+coopSaveName;
                           var pCoopSave : Integer = ParserSelectByKey('coopcampaigns');
                           if (pCoopSave=0) then
                           pCoopSave := ParserCreate('coopcampaigns');
                           ParserSetValueByKeyByHandle(pCoopSave, 'savename', coopSaveName);
                           ExecuteState('WriteSave');
                           UserProfileSaveMap(coopSaveName);
                        end;
                     end
                     else
                     UserProfileSaveMap(gstring_gui_saveload_name);"""),
]

WRITE_SAVE_PATCH = [
    ("   RecordCustomWriteString('autosave');", """   // CoopCampaigns: a named coop save instead of the network autosave
   var coopSaveName : String = 'autosave';
   var pCoopSave : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopSave<>0) and (ParserGetValueByKeyByHandle(pCoopSave, 'savename')<>'') then
   begin
      coopSaveName := ParserGetValueByKeyByHandle(pCoopSave, 'savename');
      ParserSetValueByKeyByHandle(pCoopSave, 'savename', '');
   end;
   RecordCustomWriteString(coopSaveName);"""),
]

READ_SAVE_PATCH = [("   UserProfileSaveMap(mapname);", "   UserProfileSaveMap(mapname);\n   UserProfileRefreshSavesList;")]

# Starting a coop room on a save: every PC loads its own copy of the save with that name.
NEW_GAME_PATCH = [("   LoadMapNeeded(gMap.battlemap);", """   var coopMapPath : String = gMap.battlemap;
   if (SubStr(coopMapPath, 1, 9)='coopsave:') then
   begin
      // CoopCampaigns: continue a coop save; the file lives in each player's own profile
      var coopSaveName : String = SubStr(coopMapPath, 10, StrLength(coopMapPath)-9);
      coopMapPath := '';
      UserProfileRefreshSavesList;
      var si : Integer;
      for si:=0 to UserGetProfileSavesCount-1 do
      if (UserGetProfileSaveByIndex(si)=coopSaveName) then
      coopMapPath := UserGetProfileSaveFilePathByIndex(si);
      if (coopMapPath='') then
      ErrorLog('CoopCampaigns: save not found on this PC: '+coopSaveName)
      else
      Log('CoopCampaigns: continue save '+coopMapPath);
   end;
   LoadMapNeeded(coopMapPath);""")]

# After the save is loaded: keep the saved world, take only the network session from the lobby.
LOAD_FULL_PATCH = [("if (gMapHistoricalBattle.bbattle) and (gMapHistoricalBattle.battlemap<>'') then", """if (gMapHistoricalBattle.bbattle) and (SubStr(gMapHistoricalBattle.battlemap, 1, 9)='coopsave:') then
begin
   // CoopCampaigns: continuing a coop save (no mission start scripts, no lobby teams)
   var ci : Integer;
   for ci:=0 to gc_MaxPlayerCount-1 do
   begin
      gMap.players[ci].lanid := gMapHistoricalBattle.players[ci].lanid;
      gMap.players[ci].bready := gMapHistoricalBattle.players[ci].bready;
      gMap.players[ci].bloaded := gMapHistoricalBattle.players[ci].bloaded;
      gMap.players[ci].bleave := gMapHistoricalBattle.players[ci].bleave;
      if (ci>0) then
      gMap.players[ci].bhuman := (gMapHistoricalBattle.players[ci].lanid<>0);
   end;
   gMap.players[0].name := gMapHistoricalBattle.players[0].name;
   gMap.gamestage := gMapHistoricalBattle.gamestage;
   _control_SetPlayer(0);
   Log('CoopCampaigns: save continued');
   var coopClean : TMap;
   gMapHistoricalBattle := coopClean;
end
else
if (gMapHistoricalBattle.bbattle) and (gMapHistoricalBattle.battlemap<>'') then""")]


# Joining rooms of players without the mod. Vanilla rooms carry "type char + game checksum"
# (5 chars); with script mods the game marks them "needs mod sync" and drops the connection.
# This mod changes only menus and coop missions (vanilla battles.cfg indices are kept), so such
# rooms are joinable as they are.
LAN_EVENT_PATCH = [("      checksumres := gc_result_roomchecksum_nomod;\n", """      checksumres := gc_result_roomchecksum_nomod;
      // CoopCampaigns: a room without script mods is compatible with this mod
      if (StrLength(gstring_roomchecksum)=5) and (checksumres=gc_result_roomchecksum_modneedsync) then
      begin
         checksumres := gc_result_roomchecksum_modok;
         Log('CoopCampaigns: joining a room without mods: '+gstring_roomchecksum);
      end;
""")]



def coop_fn(name, online=False):
    """Pascal function: is the current battle a coop mission (optionally: played online)."""
    return f"""// CoopCampaigns: the current battle is a coop campaign mission
function {name} : Boolean;
begin
   Result := False;
   if (not gMap.bbattle){" or (not _net_IsOnline)" if online else ""} then
   exit;
   var pCoopB : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
   Result := (pCoopB<>0) and ParserGetBoolValueByKeyByHandle(pCoopB, 'Coop');
end;
"""


def patch_inc_all(rel, patches, out_rel=None):
    """Like patch_inc, but an anchor may occur several times: every occurrence is replaced."""
    src = read(base_file(*rel))
    head, code, tail = [], [], []
    for line in src.split("\n"):
        if line.startswith(PREFIX):
            code.append(line[len(PREFIX):])
        elif code:
            tail.append(line)
        else:
            head.append(line)
    text = "\n".join(code)
    for anchor, repl, at_least in patches:
        n = text.count(anchor)
        if n < at_least or (at_least == 1 and n != 1):
            sys.exit(f"{rel[-1]}: anchor found {n} times, game/mod update? -> {anchor[:50]!r}")
        text = text.replace(anchor, repl)
    out = head + [PREFIX + l for l in text.split("\n")] + tail
    write(os.path.join(MOD_DIR, "data", *(out_rel or rel)), "\n".join(out))


def patch_plain(rel, patches):
    """Patch a plain script file (scripts/lib/*.script, data files): unique anchors."""
    text = read(base_file(*rel))
    for anchor, repl in patches:
        n = text.count(anchor)
        if n != 1:
            sys.exit(f"{rel[-1]}: anchor found {n} times, game/mod update? -> {anchor[:50]!r}")
        text = text.replace(anchor, repl)
    write(os.path.join(MOD_DIR, "data", *rel), text)


def inc_file(name, code):
    """A new state file in the game's .inc format."""
    lines = ["section.begin", f"   Name = {name}", "   Code : struct.begin"]
    lines += [PREFIX + l for l in code.strip("\n").split("\n")]
    lines += ["   struct.end", "section.end", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------
# 1. A human leaving a coop mission. The humans' lobby slots k>0 are mission players there
# (slot 1 may be the Turks), so the vanilla leave handling declared that mission player lost,
# sent rating results and could end the game. In coop nobody loses when a human leaves.
LEAVE_SESSION_PATCH = [
    ("const cAllowDebug = False;", coop_fn("CoopLeaveIgnored") + "\nconst cAllowDebug = False;", 1),
    ("if (indFrom>=0) then", "if (indFrom>=0) and (not CoopLeaveIgnored) then", 2),
    ("if (ind>=0) and (ind<gc_MaxPlayerCount) then\n",
     "if (ind>=0) and (ind<gc_MaxPlayerCount) and (not CoopLeaveIgnored) then\n", 1),
    ("if (ind>=0) and (not gMap.players[ind].bleave) then",
     "if (ind>=0) and (not gMap.players[ind].bleave) and (not CoopLeaveIgnored) then", 1),
    ("         if (ind>=0) then\n         begin\n            if (_net_IsServer) then",
     "         if (ind>=0) and (not CoopLeaveIgnored) then\n         begin\n            if (_net_IsServer) then", 1),
    ("if (not bCustomParser) and (indFrom>=0) then",
     "if (not bCustomParser) and (indFrom>=0) and (not CoopLeaveIgnored) then", 1),
    # all humans of a coop mission are allies: their lobby teams are 0 there
    ("               if (indMy>=0) and (indFrom>=0) then\n",
     "               if CoopLeaveIgnored then\n               bcanshow := True\n               else\n"
     "               if (indMy>=0) and (indFrom>=0) then\n", 1),
]

LEAVE_PROGRESS_PATCH = [
    ("procedure ExecuteStateByFlag(", coop_fn("CoopLeaveIgnored") + "\nprocedure ExecuteStateByFlag(", 1),
    # one live handler and two inside commented-out blocks
    ("if (indFrom>=0) then", "if (indFrom>=0) and (not CoopLeaveIgnored) then", 3),
]

# Chat: a human of a coop mission has no player of his own, show his nick.
CHAT_NICK = """
begin
   var pCoopNick : Pointer = gInternetShell.clients.GetByLanID(gInternetShell.lanid);
   if (pCoopNick<>nil) and ((lanInd<0) or ((lanInd>0) and gMap.bbattle and (gMap.gamestage>=gc_map_gamestage_started))) then
   name := TInternetShellClient(pCoopNick).nick;
end;"""
CHAT_PATCH = [
    ("                              if (lanInd>=0) then\n                              name := gMap.players[lanInd].name;",
     "                              if (lanInd>=0) then\n                              name := gMap.players[lanInd].name;" +
     CHAT_NICK.replace("\n", "\n                              ")),
    ("                        if (lanInd>=0) then\n                        name := gMap.players[lanInd].name;",
     "                        if (lanInd>=0) then\n                        name := gMap.players[lanInd].name;" +
     CHAT_NICK.replace("\n", "\n                        ")),
]


# ---------------------------------------------------------------------------------------------
# 2+3. Room: difficulty and game speed, chosen by the host. Speed is the vanilla
# gMap.settings.additional.gamespeed (the server applies it on start); the difficulty is stamped
# on every lobby slot's aidifficulty (unused by battles), because the start reorders the slots.
SHOW_BATTLE_PATCH += [
    ("//if bOnline and bShowPingRank then", """// CoopCampaigns: difficulty and game speed in the free box under the briefing
if (bCoop) then
begin
   var pCoopDiff : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopDiff=0) then
   pCoopDiff := ParserCreate('coopcampaigns');
   if (bServer or bOffline) then
   begin
      // the start reorders the lobby slots: keep the choice on every slot
      var dk : Integer;
      for dk:=0 to gc_MaxPlayerCount-1 do
      gMap.players[dk].aidifficulty := ParserGetIntValueByKeyByHandle(pCoopDiff, 'diff');
   end;
   var bCoopOpt : Boolean = (bServer or bOffline) and (gMap.battlestage=0);
   var elmOptBox : Integer = GetGUIElementIndexByNameParent('map_description_container', elmMain);
   var cTextCoopDiff : String = GetLocaleTableListItemByID('misc', 'campaignmenu.difficulty');
   // the same label as the in-game settings ("Game speed"), with a colon like the difficulty label
   var cTextCoopSpeed : String = GetLocaleTableListItemByID('tools', 'CFG.PROFILE.GAMESPEED');
   if (cTextCoopSpeed<>'') and (SubStr(cTextCoopSpeed, StrLength(cTextCoopSpeed), 1)<>':') then
   cTextCoopSpeed := cTextCoopSpeed+':';
   var optW : Integer = GetGUIElementWidth(elmOptBox)-24;
   var elmOpt : Integer = _gui_CreateText('tcoopdiff', elmOptBox, cTextCoopDiff, gc_halParentLeft, gc_valParentTop, 12, 14, optW, 20, gc_halLeft, gc_valMiddle, gc_font_serif_12, color, bupdate);
   elmOpt := _gui_CreateComboBox('coopdifficulty', elmOptBox, 4, 0, gc_halParentLeft, gc_valParentTop, 10, 36, optW+4, gc_halLeft, gc_valMiddle, 5, 0, gc_font_serif_12, True, eventstate, bupdate, True);
   GUIListBoxClearSilent(elmOpt);
   var di : Integer;
   for di:=0 to 3 do
   GUIListBoxAddItem(elmOpt, GetLocaleTableListItemByID('gui', 'difficulty.'+IntToStr(di+1)), di);
   SetGUIListBoxItemIndexSilent(elmOpt, GetGUIListBoxItemIndexOfTag(elmOpt, _misc_ClampInt(gMap.players[0].aidifficulty, 0, 3)));
   SetGUIElementEnabled(elmOpt, gMap.battlestage=0);
   SetGUIAllowEvents(elmOpt, bCoopOpt, False, False);
   SetGUIElementVisible(GetGUIElementIndexByNameParent('btn', elmOpt), bCoopOpt);
   elmOpt := _gui_CreateText('tcoopspeed', elmOptBox, cTextCoopSpeed, gc_halParentLeft, gc_valParentTop, 12, 70, optW, 20, gc_halLeft, gc_valMiddle, gc_font_serif_12, color, bupdate);
   elmOpt := _gui_CreateComboBox('coopspeed', elmOptBox, 4, 0, gc_halParentLeft, gc_valParentTop, 10, 92, optW+4, gc_halLeft, gc_valMiddle, 5, 0, gc_font_serif_12, True, eventstate, bupdate, True);
   GUIListBoxClearSilent(elmOpt);
   GUIListBoxAddItem(elmOpt, GetLocaleTableListItemByID('tools', 'CFG.VALUE.GAMESPEED.0'), 0);
   GUIListBoxAddItem(elmOpt, GetLocaleTableListItemByID('tools', 'CFG.VALUE.GAMESPEED.1'), 1);
   GUIListBoxAddItem(elmOpt, GetLocaleTableListItemByID('tools', 'CFG.VALUE.GAMESPEED.2'), 2);
   if (bOnline) then
   GUIListBoxAddItem(elmOpt, GetLocaleTableListItemByID('tools', 'CFG.VALUE.GAMESPEED.-1'), -1);
   SetGUIListBoxItemIndexSilent(elmOpt, GetGUIListBoxItemIndexOfTag(elmOpt, gMap.settings.additional.gamespeed));
   SetGUIElementEnabled(elmOpt, gMap.battlestage=0);
   SetGUIAllowEvents(elmOpt, bCoopOpt, False, False);
   SetGUIElementVisible(GetGUIElementIndexByNameParent('btn', elmOpt), bCoopOpt);
end
else
begin
   // a normal room after a coop one
   var elmOptBox : Integer = GetGUIElementIndexByNameParent('map_description_container', elmMain);
   var elmOld : Integer = GetGUIElementIndexByNameParent('tcoopdiff', elmOptBox);
   if (elmOld<>0) then
   RemoveGUIElement(elmOld);
   elmOld := GetGUIElementIndexByNameParent('coopdifficulty', elmOptBox);
   if (elmOld<>0) then
   RemoveGUIElement(elmOld);
   elmOld := GetGUIElementIndexByNameParent('tcoopspeed', elmOptBox);
   if (elmOld<>0) then
   RemoveGUIElement(elmOld);
   elmOld := GetGUIElementIndexByNameParent('coopspeed', elmOptBox);
   if (elmOld<>0) then
   RemoveGUIElement(elmOld);
end;

//if bOnline and bShowPingRank then"""),
]

EVENT_BATTLE_PATCH += [
    ("      'mapchooser' : begin", """      'coopdifficulty' : begin
         // CoopCampaigns: kept by the host, stamped on the lobby slots by the room
         var pCoopDiff : Integer = ParserSelectByKey('coopcampaigns');
         if (pCoopDiff=0) then
         pCoopDiff := ParserCreate('coopcampaigns');
         ParserSetIntValueByKeyByHandle(pCoopDiff, 'diff', tag);
         var dk : Integer;
         for dk:=0 to gc_MaxPlayerCount-1 do
         gMap.players[dk].aidifficulty := tag;
         gbool_gui_senddatasyncparser := True;
         ExecuteState(showstate);
      end;
      'coopspeed' : begin
         gMap.settings.additional.gamespeed := tag;
         gbool_gui_senddatasyncparser := True;
         ExecuteState(showstate);
      end;
      'mapchooser' : begin"""),
    # the room's speed is used in coop (vanilla battles always start at normal speed)
    ("               gMap.settings.additional.gamespeed := 0;\n",
     """               if (pCoopB=0) or (not ParserGetBoolValueByKeyByHandle(pCoopB, 'Coop')) then
               gMap.settings.additional.gamespeed := 0
               else
               begin
                  // CoopCampaigns: the slots were reordered: the host's difficulty on every slot again
                  var pCoopDiff : Integer = ParserSelectByKey('coopcampaigns');
                  var dk : Integer;
                  if (pCoopDiff<>0) then
                  for dk:=0 to gc_MaxPlayerCount-1 do
                  gMap.players[dk].aidifficulty := ParserGetIntValueByKeyByHandle(pCoopDiff, 'diff');
               end;
"""),
]


# ---------------------------------------------------------------------------------------------
# 4. Mission dialogs (queries) in coop: every player sees the dialog and answers it; the dialog
# goes on when all humans have answered. The host's answer is applied, inside the simulation
# tick and sent to the others as a record package (like the scenario's own net actions), so
# every PC runs the answer's trigger at the same tick. LAN messages (UI only):
#   230 host -> all: show query q            231 player -> all (host relays): f accepted q
#   232 player -> all (host relays): f's selection (unique ids), see part 5.
COOP_QUERY_FNS = coop_fn("CoopQueryOnline", online=True) + """
// CoopCampaigns: humans still in the game
function CoopQueryHumans : Integer;
begin
   Result := 0;
   var ck : Integer;
   for ck:=0 to gc_MaxPlayerCount-1 do
   if (gMap.players[ck].lanid<>0) and ((gMap.players[ck].lanid=LanMyInfoID) or (LanGetClientIndexByID(gMap.players[ck].lanid)>=0)) then
   Result := Result+1;
end;
// CoopCampaigns: how many of them have answered the current dialog
function CoopQueryAccepted : Integer;
begin
   Result := 0;
   var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopQ=0) then
   exit;
   var acc : String = ParserGetValueByKeyByHandle(pCoopQ, 'qacc');
   var ck : Integer;
   for ck:=0 to gc_MaxPlayerCount-1 do
   if (gMap.players[ck].lanid<>0) and ((gMap.players[ck].lanid=LanMyInfoID) or (LanGetClientIndexByID(gMap.players[ck].lanid)>=0))
   and StrExists(acc, '|'+IntToStr(gMap.players[ck].lanid)+'|') then
   Result := Result+1;
end;
// CoopCampaigns: host: everyone answered and the host chose -> apply on the next tick
procedure CoopQueryCheck;
begin
   var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopQ<>0) and (_net_IsServer) and (ParserGetIntValueByKeyByHandle(pCoopQ, 'qchosen')=1)
   and (CoopQueryAccepted>=CoopQueryHumans) then
   begin
      ParserSetIntValueByKeyByHandle(pCoopQ, 'qchosen', 0);
      ParserSetIntValueByKeyByHandle(pCoopQ, 'qexec', 1);
      Log('CoopCampaigns: dialog '+ParserGetValueByKeyByHandle(pCoopQ, 'q')+' accepted by all');
   end;
end;
"""

SHOW_QUERY_PATCH = [
    ("const bupdate = False;\nconst currentstatename = 'ShowQueryWindow';",
     COOP_QUERY_FNS + "\nconst bupdate = False;\nconst currentstatename = 'ShowQueryWindow';"),
    ("gbool_gui_querywindow := True;\n", """gbool_gui_querywindow := True;

// CoopCampaigns: a new dialog: nobody has answered it yet; the host shows it to everyone
var bCoopQuery : Boolean = CoopQueryOnline;
var bCoopAnswered : Boolean;
if (bCoopQuery) then
begin
   var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopQ=0) then
   pCoopQ := ParserCreate('coopcampaigns');
   if (ParserGetValueByKeyByHandle(pCoopQ, 'q')<>queryID) then
   begin
      ParserSetValueByKeyByHandle(pCoopQ, 'q', queryID);
      ParserSetValueByKeyByHandle(pCoopQ, 'qacc', '|');
      ParserSetIntValueByKeyByHandle(pCoopQ, 'qchosen', 0);
      if (_net_IsServer) then
      begin
         var pCoopMsg : Integer = _parser_ParserTemporary(True);
         ParserSetValueByKeyByHandle(pCoopMsg, 'q', queryID);
         LanSendParser(230, pCoopMsg);
      end;
   end;
   bCoopAnswered := StrExists(ParserGetValueByKeyByHandle(pCoopQ, 'qacc'), '|'+IntToStr(LanMyInfoID)+'|');
end;
"""),
    ("   SetGUIElementHoverEnabled(elmhnd, benabled);",
     "   if (bCoopAnswered) then\n   benabled := False;\n   SetGUIElementHoverEnabled(elmhnd, benabled);"),
    ("var height : Integer = posy+32;", """// CoopCampaigns: answered / all players
if (bCoopQuery) then
begin
""" + "\n".join("   " + l for l in localized("cTextCoopReady", "ready").split("\n")) + """
   posy := posy+cResultsPadding*2;
   var coopReady : String = cTextCoopReady+': '+IntToStr(CoopQueryAccepted)+'/'+IntToStr(CoopQueryHumans);
   _gui_CreateText('coopready', elmRowResults, coopReady, gc_halParentLeft, gc_valParentTop, 0, posy, GetGUIElementWidth(elmRowResults)-cTextPadding, 20, gc_halRight, gc_valTop, ui.text2.ffont, coloractive, bupdate);
   posy := posy+20;
end;
var height : Integer = posy+32;"""),
]

EVENT_QUERY_PATCH = [
    ("procedure CloseQueryWindow;", COOP_QUERY_FNS + "\nprocedure CloseQueryWindow;"),
    ("if (tag<>0) then\nbegin\n   if (gScenario.bactive) then", """if (tag<>0) and (gScenario.bactive) and CoopQueryOnline then
begin
   // CoopCampaigns: an answer in coop: tell everyone, the host's answer is the one applied
   var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopQ=0) then
   pCoopQ := ParserCreate('coopcampaigns');
   var coopMe : String = '|'+IntToStr(LanMyInfoID)+'|';
   if (not StrExists(ParserGetValueByKeyByHandle(pCoopQ, 'qacc'), coopMe)) then
   begin
      ParserSetValueByKeyByHandle(pCoopQ, 'qacc', ParserGetValueByKeyByHandle(pCoopQ, 'qacc')+IntToStr(LanMyInfoID)+'|');
      if (_net_IsServer) then
      begin
         ParserSetIntValueByKeyByHandle(pCoopQ, 'qtrig', QueryMachineResultGetTagInteger(tag));
         ParserSetIntValueByKeyByHandle(pCoopQ, 'qres', round(QueryMachineResultGetTagFloat(tag)));
         ParserSetValueByKeyByHandle(pCoopQ, 'qnext', QueryMachineResultGetNextQuery(tag));
         ParserSetIntValueByKeyByHandle(pCoopQ, 'qchosen', 1);
      end;
      var pCoopMsg : Integer = _parser_ParserTemporary(True);
      ParserSetValueByKeyByHandle(pCoopMsg, 'q', ParserGetValueByKeyByHandle(pCoopQ, 'q'));
      ParserSetIntValueByKeyByHandle(pCoopMsg, 'f', LanMyInfoID);
      LanSendParser(231, pCoopMsg);
      CoopQueryCheck;
   end;
   ExecuteState(showstate);
   tag := 0;
end;

if (tag<>0) then
begin
   if (gScenario.bactive) then"""),
]

# applies the host's answer: same code on the host (in its tick) and on the others (record)
COOP_QUERY_APPLY = """var pCoopTrig : Pointer = nil;
if (coopTrig>=0) then
pCoopTrig := gScenario.resulttriggers[coopTrig];
if (pCoopTrig<>nil) then
begin
   _scenario_EvaluateTriggerActions(pCoopTrig);
   _scenario_UpdateAIRegionsActiveStateToTriggers(gScenario);
   Log('CoopCampaigns: dialog answer, result trigger '+IntToStr(coopTrig));
end;
if (coopRes>=0) then
gScenario.results[coopRes].executecount := gScenario.results[coopRes].executecount+1;
var pCoopQA : Integer = ParserSelectByKey('coopcampaigns');
if (pCoopQA<>0) then
ParserSetValueByKeyByHandle(pCoopQA, 'q', '');
_scenario_ShowQuery(coopNext); // '' closes the dialog
"""

SCENARIO_PATCH = [("_misc_ProfilerBegin('progress:Scenario');", """_misc_ProfilerBegin('progress:Scenario');

// CoopCampaigns: host: a dialog answered by everyone is applied in this tick and recorded
if (_net_IsServer) then
begin
   var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopQ<>0) and (ParserGetIntValueByKeyByHandle(pCoopQ, 'qexec')=1) then
   begin
      ParserSetIntValueByKeyByHandle(pCoopQ, 'qexec', 0);
      var coopTrig : Integer = ParserGetIntValueByKeyByHandle(pCoopQ, 'qtrig');
      var coopRes : Integer = ParserGetIntValueByKeyByHandle(pCoopQ, 'qres');
      var coopNext : String = ParserGetValueByKeyByHandle(pCoopQ, 'qnext');
      var progressPlHnd : Integer = GetPlayerHandleByIndex(gc_playerind_progress);
      if (progressPlHnd<>0) then
      PlayerExecuteStateByHandle(progressPlHnd, 'WriteCoopQuery');
""" + "\n".join("      " + l for l in COOP_QUERY_APPLY.strip("\n").split("\n")) + """
   end;
end;""")]

WRITE_COOP_QUERY = """if (not _net_IsServer) or (not _net_IsOnline) then
exit;
var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
if (pCoopQ=0) then
exit;
// CoopCampaigns: the host's dialog answer for the other PCs
if not RecordCustomBegin('ReadCoopQuery') then
_net_ErrorLog('RecordCustomBegin(''ReadCoopQuery'')');
RecordCustomWriteInteger(ParserGetIntValueByKeyByHandle(pCoopQ, 'qtrig'));
RecordCustomWriteInteger(ParserGetIntValueByKeyByHandle(pCoopQ, 'qres'));
RecordCustomWriteString(ParserGetValueByKeyByHandle(pCoopQ, 'qnext'));
RecordCustomEnd;
SwitchTo('Nothing');"""

READ_COOP_QUERY = """if (_net_IsServer) then
exit;
// CoopCampaigns: the host's dialog answer, same tick as on the host
var coopTrig : Integer = RecordCustomReadInteger;
var coopRes : Integer = RecordCustomReadInteger;
var coopNext : String = RecordCustomReadString;
""" + COOP_QUERY_APPLY + """SwitchTo('Nothing');"""

PROGRESS_AIX_ADD = """
section.begin
   Name = WriteCoopQuery
   LanClientExecute = True
   UsedFile = True
   UsedFileName = .\\data\\scripts\\progress\\progress.inc\\writecoopquery.inc
section.end

section.begin
   Name = ReadCoopQuery
   LanClientExecute = True
   UsedFile = True
   UsedFileName = .\\data\\scripts\\progress\\progress.inc\\readcoopquery.inc
section.end
"""


# ---------------------------------------------------------------------------------------------
# 5. Selections of the other players: every PC sends its selection (unique ids) when it changes,
# the others draw a ring in the sender's color (selection.coop.<lobby slot>, see brushes.mat).
SELECTION_SEND_PATCH = [("_gui_UpdateHighlights(False);", """_gui_UpdateHighlights(False);

// CoopCampaigns: tell the other players of a coop mission what I have selected
if (_net_IsOnline) and (gMap.bbattle) and (gMap.gamestage=gc_map_gamestage_started) then
begin
   var pCoopB : Integer = ParserSelectByHandleByIndex(_parser_ParserBattles(False), gMap.battleind);
   if (pCoopB<>0) and ParserGetBoolValueByKeyByHandle(pCoopB, 'Coop') then
   begin
      var coopSel : String = '|';
      var ci : Integer;
      for ci:=0 to Min(gSelectedObjects.GetCount, 120)-1 do
      coopSel := coopSel+IntToStr(GetGameObjectUniqueIdByHandle(gSelectedObjects.Get(ci)))+'|';
      var pCoopS : Integer = ParserSelectByKey('coopcampaigns');
      if (pCoopS=0) then
      pCoopS := ParserCreate('coopcampaigns');
      if (ParserGetValueByKeyByHandle(pCoopS, 'mysel')<>coopSel) then
      begin
         ParserSetValueByKeyByHandle(pCoopS, 'mysel', coopSel);
         var pCoopMsg : Integer = _parser_ParserTemporary(True);
         ParserSetValueByKeyByHandle(pCoopMsg, 's', coopSel);
         ParserSetIntValueByKeyByHandle(pCoopMsg, 'f', LanMyInfoID);
         LanSendParser(232, pCoopMsg);
      end;
   end;
end;""")]

COOP_SESSION_FNS = """
// CoopCampaigns: redraw the units in a selection string ('|uid|uid|')
procedure CoopRefreshSelection(const sel : String);
begin
   var num : String;
   var ci : Integer;
   for ci:=1 to StrLength(sel) do
   begin
      var ch : String = SubStr(sel, ci, 1);
      if (ch='|') then
      begin
         if (num<>'') then
         begin
            var goHnd : Integer = GetGameObjectHandleByUniqueId(StrToInt(num));
            if (goHnd<>0) then
            gGuiUpdateHighlights.Add(goHnd);
         end;
         num := '';
      end
      else
      num := num+ch;
   end;
end;

// CoopCampaigns: another player's selection, kept per ring color (his lobby color)
procedure CoopShowSelection(fromId : Integer; const sel : String);
begin
   var slot : Integer = -1;
   var ck : Integer;
   for ck:=0 to gc_MaxPlayerCount-1 do
   if (gMap.players[ck].lanid=fromId) then
   begin
      slot := ck;
      break;
   end;
   if (slot<0) then
   exit;
   var pCoopS : Integer = ParserSelectByKey('coopcampaigns');
   if (pCoopS=0) then
   pCoopS := ParserCreate('coopcampaigns');
   if (ParserGetValueByKeyByHandle(pCoopS, 'ring'+IntToStr(fromId))<>'') then
   slot := ParserGetIntValueByKeyByHandle(pCoopS, 'ring'+IntToStr(fromId));
   var oldSel : String = ParserGetValueByKeyByHandle(pCoopS, 'sel'+IntToStr(slot));
   ParserSetValueByKeyByHandle(pCoopS, 'sel'+IntToStr(slot), sel);
   ParserSetIntValueByKeyByHandle(pCoopS, 'selon', 1);
   CoopRefreshSelection(oldSel);
   CoopRefreshSelection(sel);
   _gui_UpdateHighlights(True);
end;
"""

LAN_SESSION_COOP_PATCH = [
    ("const cAllowDebug = False;", COOP_QUERY_FNS + COOP_SESSION_FNS + "\nconst cAllowDebug = False;", 1),
    ("               gc_LAN_GAME_START : begin\n               end;", """               gc_LAN_GAME_START : begin
               end;
               230 : begin
                  // CoopCampaigns: the host shows a dialog
                  if (CoopQueryOnline) then
                  begin
                     var coopQuery : String = ParserGetValueByKeyByHandle(pLan, 'q');
                     var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
                     if (coopQuery<>'') and ((pCoopQ=0) or (ParserGetValueByKeyByHandle(pCoopQ, 'q')<>coopQuery) or (not gbool_gui_querywindow)) then
                     _scenario_ShowQuery(coopQuery);
                  end;
               end;
               231 : begin
                  // CoopCampaigns: a player answered the dialog
                  var coopFrom : Integer = ParserGetIntValueByKeyByHandle(pLan, 'f');
                  var coopQuery : String = ParserGetValueByKeyByHandle(pLan, 'q');
                  var pCoopQ : Integer = ParserSelectByKey('coopcampaigns');
                  if (CoopQueryOnline) and (coopFrom<>LanMyInfoID) and (pCoopQ<>0) and (ParserGetValueByKeyByHandle(pCoopQ, 'q')=coopQuery) then
                  begin
                     if (_net_IsServer) then
                     begin
                        var pCoopMsg : Integer = _parser_ParserTemporary(True);
                        ParserSetValueByKeyByHandle(pCoopMsg, 'q', coopQuery);
                        ParserSetIntValueByKeyByHandle(pCoopMsg, 'f', coopFrom);
                        LanSendParser(231, pCoopMsg);
                     end;
                     if (not StrExists(ParserGetValueByKeyByHandle(pCoopQ, 'qacc'), '|'+IntToStr(coopFrom)+'|')) then
                     ParserSetValueByKeyByHandle(pCoopQ, 'qacc', ParserGetValueByKeyByHandle(pCoopQ, 'qacc')+IntToStr(coopFrom)+'|');
                     CoopQueryCheck;
                     if (gbool_gui_querywindow) then
                     GUIExecuteState('ShowQueryWindow');
                  end;
               end;
               232 : begin
                  // CoopCampaigns: another player's selection
                  var coopFrom : Integer = ParserGetIntValueByKeyByHandle(pLan, 'f');
                  var coopSel : String = ParserGetValueByKeyByHandle(pLan, 's');
                  if (coopFrom<>LanMyInfoID) and (CoopQueryOnline) then
                  begin
                     if (_net_IsServer) then
                     begin
                        var pCoopMsg : Integer = _parser_ParserTemporary(True);
                        ParserSetValueByKeyByHandle(pCoopMsg, 's', coopSel);
                        ParserSetIntValueByKeyByHandle(pCoopMsg, 'f', coopFrom);
                        LanSendParser(232, pCoopMsg);
                     end;
                     CoopShowSelection(coopFrom, coopSel);
                  end;
               end;""", 1),
]

HIGHLIGHT_PATCH = [("""                     if (gProfile.bDbgNoBrushes) then
                     visible := False;""", """                     // CoopCampaigns: units selected by the other players of a coop mission
                     if (not bPicked) and (myPlHnd=plHnd) and (gMap.bbattle) and (_net_IsOnline) then
                     begin
                        var pCoopSel : Integer = ParserSelectByKey('coopcampaigns');
                        if (pCoopSel<>0) and (ParserGetIntValueByKeyByHandle(pCoopSel, 'selon')=1) then
                        begin
                           var coopUid : String = '|'+IntToStr(GetGameObjectUniqueIdByHandle(goHnd))+'|';
                           var ck : Integer;
                           for ck:=0 to gc_MaxPlayerCount-1 do
                           if StrExists(ParserGetValueByKeyByHandle(pCoopSel, 'sel'+IntToStr(ck)), coopUid) then
                           begin
                              mat := 'selection.coop.'+IntToStr(ck);
                              visible := True;
                              break;
                           end;
                        end;
                     end;
                     if (gProfile.bDbgNoBrushes) then
                     visible := False;""")]



def build_brushes():
    rel = ("brushes", "brushes.mat")
    # selection rings of the other players (no comments: plain material format)
    text = read(base_file(*rel)).rstrip("\n") + "\n"
    for k, (r, g, b) in enumerate(COOP_RING_COLORS):
        text += f"""
section.begin {{refkey=selection}}
   Material.Name = selection.coop.{k}
   Material.Texture.image = .\\data\\brushes\\textures\\selection.friend.dds
   Material.FrontProperties.Diffuse.Red = {r}
   Material.FrontProperties.Diffuse.Green = {g}
   Material.FrontProperties.Diffuse.Blue = {b}
   Material.FrontProperties.Diffuse.Alpha = 0.75
section.end
"""
    write(os.path.join(MOD_DIR, "data", *rel), text)


def build_progress():
    aix = ("scripts", "progress", "progress.aix")
    write(os.path.join(MOD_DIR, "data", *aix), read(base_file(*aix)).rstrip("\n") + "\n" + PROGRESS_AIX_ADD)
    inc = ("scripts", "progress", "progress.inc")
    write(os.path.join(MOD_DIR, "data", *inc, "writecoopquery.inc"), inc_file("WriteCoopQuery", WRITE_COOP_QUERY))
    write(os.path.join(MOD_DIR, "data", *inc, "readcoopquery.inc"), inc_file("ReadCoopQuery", READ_COOP_QUERY))
    patch_inc(inc + ("scenario.inc",), SCENARIO_PATCH)


def build_scripts():
    patch_inc(("scripts", "common.inc", "initmaphistoricalbattle.inc"), PATCHES)
    renaissance = "gOnlineResumeCreateMode" in read(base_file("scripts", "dmscript.global"))
    patch_inc(("gui", "menu.inc", "showmainmenu.inc"), SHOW_MENU_PATCH)
    patch_inc(("gui", "menu.inc", "eventmainmenu.inc"), event_menu_patch(renaissance))
    patch_inc(("gui", "menu.inc", "showhistoricalbattle.inc"), SHOW_BATTLE_PATCH)
    patch_inc(("gui", "menu.inc", "eventhistoricalbattle.inc"), EVENT_BATTLE_PATCH)
    patch_inc(("gui", "menu.inc", "showinternetshell.inc"), SHOW_SHELL_PATCH)
    patch_inc(("gui", "menu.inc", "showcreatejoinroom.inc"), SHOW_CREATE_ROOM_PATCH)
    patch_inc(("gui", "menu.inc", "eventcreatejoinroom.inc"), EVENT_CREATE_ROOM_PATCH)
    patch_inc(("gui", "menu.inc", "showeditorinfo.inc"), EDITOR_INFO_PATCH)
    patch_inc(("gui", "menu.inc", "showmenu.inc"), SHOW_MENU_PATCH_INGAME)
    patch_inc(("gui", "menu.inc", "eventmodalmessage.inc"), MODAL_PATCH)
    patch_inc(("gui", "menu.inc", "writesave.inc"), WRITE_SAVE_PATCH)
    patch_inc(("gui", "menu.inc", "readsave.inc"), READ_SAVE_PATCH)
    patch_inc(("gui", "menu.inc", "donewgame.inc"), NEW_GAME_PATCH)
    patch_inc(("gui", "menu.inc", "onlanevent.inc"), LAN_EVENT_PATCH)
    patch_inc_all(("gui", "menu.inc", "onlaneventsession.inc"), LEAVE_SESSION_PATCH + LAN_SESSION_COOP_PATCH)
    patch_inc_all(("gui", "menu.inc", "doprogress.inc"), LEAVE_PROGRESS_PATCH)
    patch_inc(("gui", "menu.inc", "eventchatconsole.inc"), CHAT_PATCH)
    patch_inc(("gui", "menu.inc", "showquerywindow.inc"), SHOW_QUERY_PATCH)
    patch_inc(("gui", "menu.inc", "eventquerywindow.inc"), EVENT_QUERY_PATCH)
    patch_inc(("gui", "menu.inc", "doupdateselection.inc"), SELECTION_SEND_PATCH)
    patch_plain(("scripts", "lib", "gui.script"), HIGHLIGHT_PATCH)
    build_brushes()
    build_progress()
    onloadfull = ("scripts", "common.inc", "onloadfull.inc")
    patches = list(LOAD_FULL_PATCH)
    if "_resume_AfterLoad;" in read(base_file(*onloadfull)):
        patches += RESUME_PATCH
    patch_inc(onloadfull, patches)


if __name__ == "__main__":
    BASE = None
    if "--base" in sys.argv:
        BASE = sys.argv[sys.argv.index("--base") + 1]
        print("base mod:", BASE)
    build_battles()
    build_scripts()
