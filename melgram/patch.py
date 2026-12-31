#!/usr/bin/env python3
"""
Turns the official Telegram Android source tree into Melgram.

Usage:  python3 patch.py <path-to-telegram-source>

Settings come from environment variables:
  MELGRAM_API_ID, MELGRAM_API_HASH  - your keys from my.telegram.org (required)
  MELGRAM_ACCOUNTS                  - how many accounts (default 6)
  MELGRAM_PACKAGE                   - application id (default com.melgram.app)
  MELGRAM_NAME                      - app name (default Melgram)
  MELGRAM_ABIS                      - comma separated ABIs (default arm64-v8a)

Every edit checks that it actually applied, so if Telegram changes its code
the build stops with a clear message instead of producing a broken APK.
"""
import glob
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")

API_ID = os.environ.get("MELGRAM_API_ID", "").strip()
API_HASH = os.environ.get("MELGRAM_API_HASH", "").strip()
ACCOUNTS = int(os.environ.get("MELGRAM_ACCOUNTS", "6") or "6")
PKG = (os.environ.get("MELGRAM_PACKAGE", "") or "com.melgram.app").strip()
NAME = (os.environ.get("MELGRAM_NAME", "") or "Melgram").strip()
ABIS = [a.strip() for a in (os.environ.get("MELGRAM_ABIS", "") or "arm64-v8a").split(",") if a.strip()]
BUILD = int(os.environ.get("MELGRAM_BUILD", "0") or "0")
REPO = (os.environ.get("MELGRAM_REPO", "") or "").strip()
CONTACT = (os.environ.get("MELGRAM_CONTACT", "") or "miku_gf").strip().lstrip("@")

MAIN = os.path.join(SRC, "TMessagesProj", "src", "main")
JAVA = os.path.join(MAIN, "java")
RES = os.path.join(MAIN, "res")


def fail(msg):
    print("\n[melgram] ОШИБКА: " + msg, file=sys.stderr)
    sys.exit(1)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def rx(path, pattern, repl, min_count=1, flags=0, label=None):
    """Regex replace in a file; fails if fewer than min_count matches."""
    full = os.path.join(SRC, path) if not os.path.isabs(path) else path
    if not os.path.exists(full):
        fail("не найден файл " + full)
    text = read(full)
    new, n = re.subn(pattern, repl, text, flags=flags)
    if n < min_count:
        fail("не удалось применить правку '%s' в %s (найдено %d из %d)" % (label or pattern, path, n, min_count))
    write(full, new)
    print("[melgram] %-55s %s (%d)" % (label or "edit", os.path.relpath(full, SRC), n))
    return n


def check_inputs():
    if not os.path.isdir(MAIN):
        fail("это не исходники Telegram: " + SRC)
    if not API_ID.isdigit():
        fail("не задан MELGRAM_API_ID (число с my.telegram.org)")
    if not re.fullmatch(r"[0-9a-f]{32}", API_HASH):
        fail("MELGRAM_API_HASH должен быть строкой из 32 символов 0-9a-f с my.telegram.org")
    if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", PKG):
        fail("неправильное имя пакета: " + PKG)
    if not 1 <= ACCOUNTS <= 32:
        fail("MELGRAM_ACCOUNTS должен быть от 1 до 32")
    if "telegram" in NAME.lower():
        fail("правила Telegram запрещают слово Telegram в названии форка")


# ------------------------------------------------------------------ accounts

def patch_accounts():
    uc = "TMessagesProj/src/main/java/org/telegram/messenger/UserConfig.java"
    rx(uc, r"MAX_ACCOUNT_DEFAULT_COUNT = \d+;", "MAX_ACCOUNT_DEFAULT_COUNT = %d;" % ACCOUNTS, label="аккаунты без Premium")
    rx(uc, r"MAX_ACCOUNT_COUNT = \d+;", "MAX_ACCOUNT_COUNT = %d;" % ACCOUNTS, label="максимум аккаунтов")
    rx(uc, r"return hasPremiumOnAccounts\(\) \? \d+ : \d+;", "return MAX_ACCOUNT_COUNT;", label="лимит не зависит от Premium")

    # "Add up to N accounts with Premium" hint under the account list
    rx("TMessagesProj/src/main/java/org/telegram/ui/UserInfoActivity.java",
       r"if \(!UserConfig\.hasPremiumOnAccounts\(\)\) \{(\s*final int moreAccounts)",
       r"if (false) {\1", label="убрать рекламу Premium про аккаунты")

    # Native network layer keeps one ConnectionsManager per account
    rx("TMessagesProj/jni/tgnet/Defines.h", r"#define MAX_ACCOUNT_COUNT \d+",
       "#define MAX_ACCOUNT_COUNT %d" % ACCOUNTS, label="аккаунты в нативном коде")

    cases = []
    for i in range(ACCOUNTS):
        head = "        case %d:\n" % i
        if i == ACCOUNTS - 1:
            head += "        default:\n"
        cases.append(head + "            static ConnectionsManager instance%d(%d);\n            return instance%d;\n" % (i, i, i))
    body = ("ConnectionsManager& ConnectionsManager::getInstance(int32_t instanceNum) {\n"
            "    switch (instanceNum) {\n" + "".join(cases) + "    }\n}\n")
    rx("TMessagesProj/jni/tgnet/ConnectionsManager.cpp",
       r"ConnectionsManager& ConnectionsManager::getInstance\(int32_t instanceNum\) \{.*?\n\}\n",
       lambda m: body, flags=re.S, label="отдельное соединение на каждый аккаунт")


# ------------------------------------------------------------------ identity

def patch_identity():
    bv = "TMessagesProj/src/main/java/org/telegram/messenger/BuildVars.java"
    rx(bv, r"public static int APP_ID = \d+;", "public static int APP_ID = %s;" % API_ID, label="api_id")
    rx(bv, r'public static String APP_HASH = "[0-9a-f]+";', 'public static String APP_HASH = "%s";' % API_HASH, label="api_hash")

    rx("gradle.properties", r"(?m)^APP_PACKAGE=.*$", "APP_PACKAGE=" + PKG, label="имя пакета")

    # google-services.json must list our package or the gradle plugin refuses to build.
    # The library module still looks up "org.telegram.messenger", so the original
    # clients are kept and copies with the Melgram package are added next to them.
    import json
    found = 0
    for gs in glob.glob(os.path.join(SRC, "**", "google-services.json"), recursive=True):
        data = json.loads(read(gs))
        clients = data.get("client", [])
        extra = []
        for c in clients:
            name = c["client_info"]["android_client_info"]["package_name"]
            if name.startswith("org.telegram.messenger"):
                copy = json.loads(json.dumps(c))
                copy["client_info"]["android_client_info"]["package_name"] = PKG + name[len("org.telegram.messenger"):]
                extra.append(copy)
        known = {c["client_info"]["android_client_info"]["package_name"] for c in clients}
        clients.extend(e for e in extra if e["client_info"]["android_client_info"]["package_name"] not in known)
        write(gs, json.dumps(data, indent=2))
        found += 1
        print("[melgram] %-55s %s (+%d)" % ("google-services.json", os.path.relpath(gs, SRC), len(extra)))
    if found == 0:
        fail("не найден google-services.json")

    # Only the main app module is built; the others need Huawei/HockeyApp setup
    rx("settings.gradle", r"(?m)^include ':TMessagesProj_App(Huawei|HockeyApp|Standalone|Tests)'\s*$\n?", "",
       min_count=1, label="убрать лишние модули сборки")

    # App name in every language
    names = 0
    for f in glob.glob(os.path.join(RES, "values*", "strings.xml")):
        text = read(f)
        new = re.sub(r'<string name="AppName">[^<]*</string>', '<string name="AppName">%s</string>' % NAME, text)
        new = re.sub(r'<string name="AppNameBeta">[^<]*</string>', '<string name="AppNameBeta">%s Beta</string>' % NAME, new)
        if new != text:
            write(f, new)
            names += 1
    if names == 0:
        fail("не нашёл строку AppName")
    print("[melgram] %-55s %d файлов" % ("название " + NAME, names))

    # Own Android account type and contact mime types, so Melgram and the
    # official Telegram can be installed side by side without conflicts
    rx("TMessagesProj/src/main/res/xml/auth.xml", r'android:accountType="org\.telegram\.messenger"',
       'android:accountType="%s"' % PKG, label="тип аккаунта Android")
    rx("TMessagesProj/src/main/res/xml/sync_contacts.xml", r'android:accountType="org\.telegram\.messenger"',
       'android:accountType="%s"' % PKG, label="синхронизация контактов")
    rx("TMessagesProj/src/main/res/xml/auth_menu.xml", r'android:targetPackage="org\.telegram\.messenger"',
       'android:targetPackage="%s"' % PKG, label="меню аккаунта")
    rx("TMessagesProj/src/main/java/org/telegram/messenger/ContactsController.java",
       r'"org\.telegram\.messenger"', '"%s"' % PKG, label="тип аккаунта в коде")
    mime_old = r"vnd\.org\.telegram\.messenger\.android"
    mime_new = "vnd.%s.android" % PKG
    rx("TMessagesProj/src/main/res/xml/contacts.xml", mime_old, mime_new, label="типы контактов")
    hits = 0
    for f in glob.glob(os.path.join(JAVA, "**", "*.java"), recursive=True):
        text = read(f)
        if "vnd.org.telegram.messenger.android" in text:
            write(f, text.replace("vnd.org.telegram.messenger.android", mime_new))
            hits += 1
    print("[melgram] %-55s %d файлов" % ("типы контактов в коде", hits))


# ------------------------------------------------------------------ Android Gradle Plugin compatibility

def patch_gradle_compat():
    """AGP 9 removed android.defaults.buildfeatures.buildconfig.

    The official source from 13.4.0 uses AGP 9.5.x but still ships that
    obsolete global flag. Remove it only for AGP 9+; every Android module
    that needs generated BuildConfig declares buildFeatures.buildConfig.
    """
    top = read(os.path.join(SRC, "build.gradle"))
    m = re.search(r"com\.android\.tools\.build:gradle:(\d+)\.", top)
    major = int(m.group(1)) if m else 0
    if major < 9:
        return
    path = os.path.join(SRC, "gradle.properties")
    contents = read(path)
    contents, count = re.subn(
        r"(?m)^android\.defaults\.buildfeatures\.buildconfig\s*=.*(?:\r?\n|$)",
        "", contents
    )
    if count:
        write(path, contents)
    print("[melgram] %-55s %d" %
          ("совместимость с AGP %d (убрать старый buildconfig)" % major, count))


# ------------------------------------------------------------------ build size

def patch_abis():
    abis = ", ".join('"%s"' % a for a in ABIS)
    rx("TMessagesProj_App/build.gradle",
       r"(\n\s*afat \{\s*ndk \{\s*abiFilters )[^\n]+",
       lambda m: m.group(1) + abis, label="архитектуры: " + ", ".join(ABIS))

    # ccache: repeat builds reuse already compiled C/C++ code
    if os.environ.get("MELGRAM_CCACHE") == "1":
        for gradle_file in ("TMessagesProj/build.gradle", "TMessagesProj_App/build.gradle"):
            rx(gradle_file, r"arguments '-DANDROID_STL=c\+\+_static'",
               "arguments '-DCMAKE_C_COMPILER_LAUNCHER=ccache', '-DCMAKE_CXX_COMPILER_LAUNCHER=ccache', '-DANDROID_STL=c++_static'",
               label="кэш компиляции C++")


# ------------------------------------------------------------------ icon

def copy_tree(src_dir, dst_dir):
    count = 0
    for root, _, files in os.walk(src_dir):
        rel = os.path.relpath(root, src_dir)
        target = os.path.join(dst_dir, rel)
        os.makedirs(target, exist_ok=True)
        for name in files:
            base = os.path.splitext(name)[0]
            # a resource may exist as .png and .webp - remove other variants
            for other in glob.glob(os.path.join(target, base + ".*")):
                if os.path.basename(other) != name:
                    os.remove(other)
            shutil.copy2(os.path.join(root, name), os.path.join(target, name))
            count += 1
    return count


def adapt_generated_tl():
    """13.5 generates a subset of the schema. Rewrite only our copied Java
    overlays, never upstream sources. Earlier Telegram keeps its own TL types.
    """
    cm = read(os.path.join(JAVA, "org/telegram/tgnet/ConnectionsManager.java"))
    if "private void sendRequestInternal(TLMethod<?> object," not in cm:
        return
    names = {
        "TLRPC." + t: "TLGen_" + t for t in ("User", "Chat", "Dialog", "InputPeer")
    }
    names.update({
        "TLRPC.TL_peer" + t: "TLGen_Peer_peer" + t for t in ("User", "Chat", "Channel")
    })
    for name in ("messages_readHistory", "messages_readMessageContents",
                 "channels_readHistory", "channels_readMessageContents",
                 "messages_readEncryptedHistory", "messages_readDiscussion",
                 "messages_setTyping", "messages_setEncryptedTyping",
                 "messages_sendMultiMedia", "messages_forwardMessages"):
        names["TLRPC.TL_" + name] = "TLMethod_" + name
    names.update({
        "TL_stories.TL_stories_readStories": "TLMethod_stories_readStories",
        "TL_stories.TL_stories_incrementStoryViews": "TLMethod_stories_incrementStoryViews",
        "TL_account.updateStatus": "TLMethod_account_updateStatus",
        "TLRPC.TL_inputPeerSelf": "TLGen_InputPeer_inputPeerSelf",
        "TLRPC.TL_messages_affectedMessages": "TLGen_messages_AffectedMessages",
    })
    token = re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b")
    for path in sorted(glob.glob(os.path.join(JAVA, "org/telegram/*/Melgram*.java"))):
        old = read(path)
        java = token.sub(lambda m: names[m.group(0)], old)
        if os.path.basename(path) == "MelgramGhost.java":
            # 13.5 represents Boolean responses as boxed scheme enums.
            java = java.replace("new TLRPC.TL_boolTrue()", "new TLEnumObject<>(TLGen_Bool.boolTrue)")
            java = java.replace("TLObject req;", "TLMethod<?> req;")
            java = java.replace("import org.telegram.tgnet.tl.TL_stories;", "import org.telegram.tgnet.TLEnumObject;")
            java = java.replace("import org.telegram.tgnet.tl.TL_account;", "import org.telegram.tgnet.TLMethod;")
        if java != old:
            # Generated classes live in one package; import exactly the ones used.
            imports = sorted(set(re.findall(r"\b(?:TLGen|TLMethod)_\w+", java)))
            java = java.replace(";\n", ";\n\n" + "\n".join(
                "import org.telegram.tlgen.%s;" % name for name in imports) + "\n", 1)
            write(path, java)
    print("[melgram] model overlay adapted to generated TL schema")


def patch_icon():
    n = copy_tree(os.path.join(HERE, "res"), RES)
    print("[melgram] %-55s %d файлов" % ("иконка и ресурсы Melgram", n))
    n = copy_tree(os.path.join(HERE, "java"), JAVA)
    print("[melgram] %-55s %d файлов" % ("код Melgram", n))

    # Settings -> "Иконка Melgram", right after Language
    sa = "TMessagesProj/src/main/java/org/telegram/ui/SettingsActivity.java"
    rx(sa,
       r"(\n(\s*)items\.add\(SettingCell\.Factory\.of\(10,[^\n]*SettingsLanguage[^\n]*\n)",
       lambda m: m.group(1) + m.group(2) +
       'items.add(SettingCell.Factory.of(1001, IconBackgroundColors.GREEN.top, IconBackgroundColors.GREEN.bottom, '
       'R.drawable.melgram_settings_icon, "Настройки Melgram", "Иконки, звуки, улучшения · " + org.telegram.messenger.MelgramUpdater.versionText()));\n',
       label="пункт в настройках")
    rx(sa,
       r"(\n(\s*)case 10:\s*\n\s*presentSettingFragment\(new LanguageSelectActivity\(\)\);\s*\n\s*break;)",
       lambda m: m.group(1) + "\n" + m.group(2) + "case 1001:\n" + m.group(2) +
       "    presentSettingFragment(new org.telegram.ui.MelgramSettingsFragment());\n" +
       m.group(2) + "    break;",
       label="открытие настроек Melgram")


# ------------------------------------------------------------------ updates

def patch_updates():
    props = read(os.path.join(SRC, "gradle.properties"))
    m = re.search(r"(?m)^APP_VERSION_NAME=(.+)$", props)
    if not m:
        fail("не нашёл APP_VERSION_NAME в gradle.properties")
    version = m.group(1).strip()
    url = "https://raw.githubusercontent.com/%s/main/update.json" % REPO if REPO else ""
    api_url = "https://api.github.com/repos/%s/contents/update.json?ref=main" % REPO if REPO else ""
    java = (
        "package org.telegram.messenger;\n\n"
        "/** Generated by Melgram patch.py */\n"
        "public final class MelgramBuild {\n"
        "    public static final int BUILD = %d;\n"
        "    public static final String VERSION = \"%s\";\n"
        "    public static final String UPDATE_URL = \"%s\";\n"
        "    public static final String UPDATE_API_URL = \"%s\";\n"
        "    public static final String CONTACT = \"%s\";\n"
        "    public static final String[] DISABLED_FEATURES = {%s};\n\n"
        "    private MelgramBuild() {\n    }\n"
        "}\n" % (BUILD, version, url, api_url, CONTACT, ", ".join('"%s"' % k for k in DISABLED)))
    write(os.path.join(JAVA, "org", "telegram", "messenger", "MelgramBuild.java"), java)
    print("[melgram] %-55s %s, сборка %d" % ("версия Melgram", version, BUILD))

    rx("TMessagesProj/src/main/java/org/telegram/ui/LaunchActivity.java",
       r"(protected void onResume\(\) \{\s*\n(\s*)super\.onResume\(\);)",
       lambda mm: mm.group(1) + "\n" + mm.group(2) +
       "try { org.telegram.messenger.MelgramUpdater.checkAuto(this); } catch (Throwable ignore) { }",
       label="проверка обновлений при запуске")



# ------------------------------------------------------------------ soft features
#
# Optional features (from Nekogram and Melgram's own). If a future Telegram
# version moves the code a feature hooks into, the feature is skipped instead
# of failing the build; the app then shows it as unavailable.

DISABLED = []
MC = "org.telegram.messenger.MelgramConfig"
J = "TMessagesProj/src/main/java/org/telegram/"


def soft_feature(key, label, edits):
    """edits: (path, pattern, replacement) - pattern must match exactly once;
    replacement None only checks that the pattern exists."""
    staged = {}
    for path, pattern, repl in edits:
        full = os.path.join(SRC, path)
        if full not in staged:
            if not os.path.exists(full):
                return _skip(key, label, "нет файла " + path)
            staged[full] = read(full)
        matches = len(re.findall(pattern, staged[full]))
        if matches != 1:
            return _skip(key, label, "место правки в %s найдено %d раз" % (os.path.basename(path), matches))
        if repl is not None:
            staged[full] = re.sub(pattern, repl, staged[full])
    for full, text in staged.items():
        write(full, text)
    print("[melgram] %-55s ok" % label)


def _skip(key, label, why):
    DISABLED.append(key)
    print("[melgram] %-55s ПРОПУЩЕНО: %s" % (label, why))
    print("::warning::Melgram: функция «%s» пропущена (%s)" % (label, why))


def after(code):
    return lambda m: m.group(0) + code


def patch_features():
    # The AndroidX FileProvider must explicitly expose the dedicated private
    # media-archive folder; otherwise saved attachments cannot be opened.
    # This is a required storage-integrity patch, not a silently skipped feature.
    rx("TMessagesProj/src/main/res/xml/provider_paths.xml",
       r'(<files-path name="cache" path="/cache/"/>)(?!\s*<files-path name="melgram_saved_media")',
       lambda m: m.group(1) + '\n    <files-path name="melgram_saved_media" path="/melgram_saved_media/" />',
       label="доступ к архивным медиа через Android FileProvider")
    soft_feature("hide_stories", "скрыть истории", [
        (J + "ui/Stories/StoriesController.java", r"public boolean hasStories\(\) \{",
         after("\n        if (%s.hideStories()) return false;" % MC)),
    ])
    soft_feature("time_seconds", "время с секундами", [
        (J + "messenger/LocaleController.java", r"public FastDateFormat getFormatterDayWithSeconds\(\)", None),
        (J + "messenger/LocaleController.java", r"public FastDateFormat getFormatterDay\(\) \{",
         after("\n        if (%s.timeWithSeconds()) return getFormatterDayWithSeconds();" % MC)),
    ])
    soft_feature("no_number_rounding", "точные числа", [
        (J + "messenger/LocaleController.java", r"public static String formatShortNumber\(int number, int\[\] rounded\) \{",
         after("\n        if (%s.noNumberRounding()) { if (rounded != null) rounded[0] = number; return %s.formatExact(number); }" % (MC, MC))),
    ])
    soft_feature("no_jump_next_channel", "не переходить к следующему каналу", [
        (J + "ui/ChatActivity.java", r"final boolean allowPullingDownScroll = ",
         after("!%s.noJumpToNextChannel() && " % MC)),
    ])
    soft_feature("hide_keyboard_on_scroll", "прятать клавиатуру при прокрутке", [
        (J + "ui/ChatActivity.java", r"\} else if \(newState == RecyclerView\.SCROLL_STATE_DRAGGING\) \{(?=\s*\n\s*pollHintCell = null;)",
         after("\n                        if (%s.hideKeyboardOnScroll()) {\n"
               "                            if (isKeyboardVisible()) {\n"
               "                                AndroidUtilities.hideKeyboard(getParentActivity() != null ? getParentActivity().getCurrentFocus() : null);\n"
               "                            } else if (chatActivityEnterView != null) {\n"
               "                                chatActivityEnterView.hidePopup(true);\n"
               "                            }\n"
               "                        }" % MC)),
    ])
    soft_feature("ask_before_call", "спрашивать перед звонком", [
        (J + "ui/Components/AlertsCreator.java", r"public static void createCallDialogAlert\(BaseFragment fragment, (?:TLRPC\.User|TLGen_User) user, boolean videoCall\)", None),
        (J + "ui/Components/voip/VoIPHelper.java",
         r"public static void startCall\((?:TLRPC\.User|TLGen_User) user, boolean videoCall, boolean canVideoCall, final Activity activity, (?:TLRPC\.UserFull|TLGen_UserFull) userFull, AccountInstance accountInstance\) \{",
         after("\n\t\tif (user != null && %s.shouldAskBeforeCall(user.id) && activity instanceof org.telegram.ui.LaunchActivity) {\n"
               "\t\t\torg.telegram.ui.ActionBar.BaseFragment melgramLast = ((org.telegram.ui.LaunchActivity) activity).getActionBarLayout().getLastFragment();\n"
               "\t\t\tif (melgramLast != null) {\n"
               "\t\t\t\t%s.markCallAsked(user.id);\n"
               "\t\t\t\torg.telegram.ui.Components.AlertsCreator.createCallDialogAlert(melgramLast, user, videoCall);\n"
               "\t\t\t\treturn;\n"
               "\t\t\t}\n"
               "\t\t}" % (MC, MC))),
    ])
    soft_feature("silence_non_contacts", "без звука от незнакомых", [
        (J + "messenger/NotificationsController.java", r"\n(\s*)if \(!notifyDisabled && dialog_id == override_dialog_id && chat != null\) \{",
         lambda m: "\n" + m.group(1) + "if (%s.silenceNonContacts() && chat == null && getContactsController().contactsDict.get(userId) == null) {\n" % MC
                   + m.group(1) + "    notifyDisabled = true;\n" + m.group(1) + "}" + m.group(0)),
    ])
    gv = J + "ui/Components/ChatGreetingsView.java"
    soft_feature("no_greeting_sticker", "убрать стикер-приветствие", [
        (gv, r"\n(\s*)boolean wasDraw;", lambda m: m.group(0) + "\n" + m.group(1) + "boolean showGreetings = !%s.noGreetingSticker();" % MC),
        (gv, r"addView\(titleView, LayoutHelper\.createLinear\(LayoutHelper\.WRAP_CONTENT, LayoutHelper\.WRAP_CONTENT, Gravity\.CENTER_HORIZONTAL, 20, 6, 20, 6\)\);",
         lambda m: "addView(titleView, LayoutHelper.createLinear(LayoutHelper.WRAP_CONTENT, LayoutHelper.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL, 20, showGreetings || preview ? 6 : -2, 20, 6));"),
        (gv, r"if \(getMeasuredHeight\(\) > MeasureSpec\.getSize\(heightMeasureSpec\) && !preview\) \{",
         lambda m: "if ((!showGreetings || getMeasuredHeight() > MeasureSpec.getSize(heightMeasureSpec)) && !preview) {"),
    ])
    soft_feature("no_appbar_shadow", "без тени под верхней панелью", [
        (J + "ui/ActionBar/ActionBarLayout.java", r"headerShadowDrawable = getResources\(\)\.getDrawable\(R\.drawable\.header_shadow\)\.mutate\(\);",
         lambda m: "headerShadowDrawable = %s.noAppBarShadow() ? null : getResources().getDrawable(R.drawable.header_shadow).mutate();" % MC),
    ])
    profile_source = read(os.path.join(SRC, J + "ui/ProfileActivity.java"))
    if "private void updateGooey()" in profile_source:
        # Telegram 13.4 moved the avatar morphing into setHideProgress().
        soft_feature("no_gooey_avatar", "без жидкой анимации аватара", [
            (J + "ui/ProfileActivity.java",
             r"if \(isTopic\) \{(?=\s*\n\s*avatarGooey\.setAlpha\(1f - v\);)",
             lambda m: "if (isTopic || %s.noGooeyAvatar()) {" % MC),
        ])
    else:
        soft_feature("no_gooey_avatar", "без жидкой анимации аватара", [
            (J + "ui/ProfileActivity.java", r"\} else \{(?=\s*\n\s*avatarGooey\.setPullProgress\(pullUpProgress\);)",
             lambda m: "} else if (%s.noGooeyAvatar()) {\n"
                       "            avatarGooey.setAlpha(MathUtils.clamp(1f - (pullUpProgress - 0.5f) / 0.5f, 0f, 1f));\n"
                       "            avatarGooey.setBlurIntensity(0f);\n"
                       "            avatarGooey.setGooeyEnabled(false);\n"
                       "        } else {" % MC),
        ])
    soft_feature("no_media_preview", "без миниатюр в списке чатов", [
        (J + "ui/Cells/DialogCell.java", r"private int thumbsCount;", None),
        (J + "ui/Cells/DialogCell.java", r"public void updateMessageThumbs\(\) \{",
         after("\n        if (%s.noMediaPreview()) { thumbsCount = 0; return; }" % MC)),
    ])
    da = J + "ui/DialogsActivity.java"
    st = "org.telegram.ui.MelgramScrollTop"
    soft_feature("scroll_top_button", "кнопка «Наверх» в списке чатов", [
        (J + "ui/Components/FragmentFloatingButton.java", r"public static FrameLayout\.LayoutParams createSubButtonLayoutParams\(\)", None),
        (da, r"contentView\.addView\(floatingButtonStories, FragmentFloatingButton\.createSubButtonLayoutParams\(\)\);",
         after("\n        %s.create(context, resourceProvider, contentView, DialogsActivity.this);" % st)),
        (da, r"viewPage\.addView\(viewPage\.listView, LayoutHelper\.createFrame\(LayoutHelper\.MATCH_PARENT, LayoutHelper\.MATCH_PARENT\)\);",
         after("\n            %s.watch(DialogsActivity.this, viewPage.listView);" % st)),
        (da, r"final float baseTranslationY = top\s*- floatingButtonPanOffset;",
         after("\n        %s.updateOffset(DialogsActivity.this, baseTranslationY, floatingButtonStories);" % st)),
        (da, r"final boolean isVisible = !\(onlySelect && initialDialogsType != 10[^;]*;",
         after("\n        %s.setAllowed(DialogsActivity.this, isVisible);" % st)),
        (da, r"floatingButtonStories\.updateColors\(\);",
         after("\n                %s.updateColors(DialogsActivity.this);" % st)),
    ])
    soft_feature("account_background", "фоновое соединение по аккаунтам", [
        (J + "tgnet/ConnectionsManager.java", r"public void setPushConnectionEnabled\(boolean value\)", None),
        (J + "tgnet/ConnectionsManager.java", r"public boolean isPushConnectionEnabled\(\) \{",
         after("\n        if (%s.backgroundOff(currentAccount)) return false;" % MC)),
    ])
    soft_feature("quiet_hours", "тихие часы", [
        (J + "messenger/NotificationsController.java", r"\n(\s*)if \(!notifyDisabled && dialog_id == override_dialog_id && chat != null\) \{",
         lambda m: "\n" + m.group(1) + "if (%s.inQuietHours(currentAccount)) {\n" % MC
                   + m.group(1) + "    notifyDisabled = true;\n" + m.group(1) + "}" + m.group(0)),
    ])
    # Upstream sends a photo's caption twice on Android MessagingStyle: the
    # media message already contains "\uD83D\uDDBC " + caption; the extra item
    # looks like a second chat message and also bypasses disabled previews.
    soft_feature("single_photo_caption_notification", "подписи к фотографиям без дублей", [
        (J + "messenger/NotificationsController.java",
         r"if \(!TextUtils\.isEmpty\(messageObject\.caption\)\) \{\s*messagingStyle\.addMessage\(messageObject\.caption, \(\(long\) messageObject\.messageOwner\.date\) \* 1000, person\);\s*\}",
         lambda m: "/* Melgram: image caption is already part of its media notification. */"),
    ])
    soft_feature("ghost_mode", "режим призрака", [
        (J + "tgnet/ConnectionsManager.java",
         r"private void sendRequestInternal\((?:TLObject|TLMethod<\?>) object, RequestDelegate onComplete, RequestDelegateTimestamp onCompleteTimestamp, QuickAckDelegate onQuickAck, WriteToSocketDelegate onWriteToSocket, int flags, int datacenterId, int connectionType, boolean immediate, int requestToken\) \{",
         after("\n        if (org.telegram.messenger.MelgramGhost.intercept(currentAccount, object, onComplete, onCompleteTimestamp)) return;")),
    ])
    ca = J + "ui/ChatActivity.java"
    gu = "org.telegram.ui.MelgramGhostUi"
    soft_feature("ghost_quick", "быстрый переключатель призрака", [
        (J + "ui/DialogsActivity.java", r"\n(\s*)io\.addGap\(\);(?=\s*\n\s*io\.add\(R\.drawable\.outline_groups_24, getString\(R\.string\.NewGroup\))",
         lambda m: "\n" + m.group(1) + "%s.addMenuItem(this, io);" % gu + m.group(0)),
        (J + "ui/MainTabsActivity.java", r"\n(\s*)if \(UserConfig\.getActivatedAccountsCount\(\) < UserConfig\.MAX_ACCOUNT_COUNT\) \{(?=\s*\n\s*o\.add\(R\.drawable\.msg_addbot)",
         lambda m: "\n" + m.group(1) + "%s.addMenuItem(this, o);" % gu + m.group(0)),
    ])
    soft_feature("ghost_read_menu", "«Прочитать для собеседника» в меню чата", [
        (ca, r"translateItem = headerItem\.lazilyAddSubItem\(translate, R\.drawable\.msg_translate, LocaleController\.getString\(R\.string\.TranslateMessage\)\);",
         after("\n            if (%s.ghost(%s.GHOST_READ) && !DialogObject.isEncryptedDialog(dialog_id)) headerItem.lazilyAddSubItem(%s.MENU_READ, R.drawable.msg_markread, \"Прочитать для собеседника\");" % (MC, MC, gu))),
        (ca, r"\} else if \(id == report\) \{",
         lambda m: "} else if (id == %s.MENU_READ) {\n                    %s.readForReal(ChatActivity.this, dialog_id);\n                " % (gu, gu) + m.group(0)),
    ])

    # Optional local-history hooks. The SQLite archive is separate from Telegram's cache.
    ms = J + "messenger/MessagesStorage.java"
    mh = "org.telegram.messenger.MelgramHistory"
    soft_feature("history_new", "история новых сообщений", [
        (ms, r"private void putMessagesInternal\(ArrayList<TLRPC\.Message> messages, boolean withTransaction, boolean doNotUpdateDialogDate, int downloadMask, boolean ifNoLastMessage, int mode, long threadMessageId\) \{",
         after("\n        if (mode == ChatActivity.MODE_DEFAULT) %s.captureBatch(currentAccount, messages);" % mh)),
    ])
    soft_feature("history_loaded", "история загруженных сообщений", [
        (ms, r"public void putMessages\((?:TLRPC\.messages_Messages|TLGen_messages_Messages) messages, long dialogId, int load_type, int max_id, boolean createDialog, int mode, long threadMessageId\) \{",
         after("\n        if (mode == ChatActivity.MODE_DEFAULT && messages != null) %s.captureBatch(currentAccount, messages.messages);" % mh)),
    ])
    soft_feature("history_edit", "история правок", [
        (ms, r"public void replaceMessageIfExists\(TLRPC\.Message message, ArrayList<(?:TLRPC\.User|TLGen_User)> users, ArrayList<(?:TLRPC\.Chat|TLGen_Chat)> chats, boolean broadcast\) \{",
         after("\n        %s.capture(currentAccount, message);" % mh)),
    ])
    soft_feature("history_deleted", "история удаления", [
        (ms, r"private ArrayList<Long> markMessagesAsDeletedInternal\(long dialogId, ArrayList<Integer> messages, boolean deleteFiles, int mode, int threadMessageId\) \{",
         after("\n        if (mode == ChatActivity.MODE_DEFAULT) %s.markDeleted(currentAccount, dialogId, messages);" % mh)),
    ])
    soft_feature("history_deleted_precise", "сохранить перед удалением", [
        (ms, r"int mid = cursor\.intValue\(5\);\s*\n\s*unknownMessages\.remove\(\(Integer\) mid\);",
         after("\n                        try {\n"
               "                            NativeByteBuffer buf = cursor.byteBufferValue(1);\n"
               "                            if (buf != null) {\n"
               "                                TLRPC.Message old = TLRPC.Message.TLdeserialize(buf, buf.readInt32(false), false);\n"
               "                                if (old != null) { if (old.dialog_id == 0) old.dialog_id = did; %s.capture(currentAccount, old); }\n"
               "                                buf.reuse();\n"
               "                            }\n"
               "                        } catch (Throwable ignored) { }\n"
               "                        %s.markDeleted(currentAccount, did, java.util.Collections.singletonList(mid));" % (mh, mh))),
    ])
    soft_feature("history_deleted_channel", "история очистки канала", [
        (ms, r"private ArrayList<Long> markMessagesAsDeletedInternal\(long channelId, int mid, boolean deleteFiles\) \{",
         after("\n        %s.markDeletedThrough(currentAccount, -channelId, mid);" % mh)),
    ])
    ca = J + "ui/ChatActivity.java"
    soft_feature("history_chat_menu", "просмотр истории чата", [
        (ca, r"translateItem = headerItem\.lazilyAddSubItem\(translate, R\.drawable\.msg_translate, LocaleController\.getString\(R\.string\.TranslateMessage\)\);",
         after("\n            if (!DialogObject.isEncryptedDialog(dialog_id)) headerItem.lazilyAddSubItem(18009511, R.drawable.msg_edit, \"История чата\");")),
        (ca, r"\} else if \(id == report\) \{",
         lambda m: "} else if (id == 18009511) {\n                    presentFragment(new org.telegram.ui.MelgramHistoryFragment(dialog_id));\n                " + m.group(0)),
    ])
    # Reinsert archived text into the same batch when Telegram loads messages.
    # Only fill gaps within a loaded range, as AyuGram does. Never inject into
    # secret chats, topics, scheduled messages, or otherwise special views.
    soft_feature("history_restore_inline", "возвращать удалённые из архива в переписку", [
        (J + "ui/ChatActivity.java",
         r"ArrayList<MessageObject> messArr = \(ArrayList<MessageObject>\) args\[2\];",
         after("\n        if (mode == MODE_DEFAULT && currentEncryptedChat == null && !isThreadChat() && !isTopic\n"
               "                && ((Long) args[0]) == dialog_id\n"
               "                && (currentUser == null || !currentUser.bot || org.telegram.messenger.MelgramConfig.get(org.telegram.messenger.MelgramConfig.HISTORY_BOTS))) {\n"
               "            org.telegram.messenger.MelgramHistory.injectDeletedBatch(currentAccount, dialog_id,\n"
               "                    messArr, currentChat != null && ChatObject.isChannel(currentChat));\n"
               "        }")),
    ])
    soft_feature("history_touch_marker", "нажатие на значок истории рядом со временем", [
        (J + "ui/Cells/ChatMessageCell.java",
         r"public boolean onTouchEvent\(MotionEvent event\) \{",
         after("\n        if (currentMessageObject != null && timeLayout != null && org.telegram.ui.MelgramBubbleOverlay.handleTouch(this, event, currentMessageObject, getTimeX(), getTimeY(), timeLayout.getWidth())) return true;")),
    ])
    # Do not suppress MessagesStorage deletes or mutate NotificationCenter arguments.
    # Telegram's canonical database must stay authoritative; Melgram keeps a
    # separate archive and restores historical text only when loading a chat.
    # AyuGram puts its marks INSIDE the timestamp text, so Telegram measures
    # and lays out the full label correctly. Avoid floating overlay icons.
    melgram_cell = J + "ui/Cells/ChatMessageCell.java"
    soft_feature("history_ayu_timestamp", "метки AyuGram внутри времени сообщения", [
        (melgram_cell,
         r"if \(currentMessageObject\.messageOwner\.video_processing_pending\) \{\s*timeString = formatString\(R\.string\.ScheduledTimeApprox, timeString\);\s*\}",
         after("\n        timeString = org.telegram.messenger.MelgramHistory.formatAyuTime(currentAccount, messageObject, edited, timeString, this);")),
        (melgram_cell, r"timeTextWidth = timeWidth = \(int\) Math\.ceil\(Theme\.chat_timePaint\.measureText\(currentTimeString, 0, currentTimeString == null \? 0 : currentTimeString\.length\(\)\)\);",
         lambda m: "currentTimeString = org.telegram.ui.MelgramTimestampMarks.decorate(currentTimeString);\n        "
                   "timeTextWidth = timeWidth = org.telegram.ui.MelgramTimestampMarks.measure(currentTimeString, Theme.chat_timePaint);"),
    ])
    soft_feature("plain_replies", "отключить цветные ответы", [
        (J + "ui/Components/ReplyMessageLine.java",
         r"final boolean dark = resourcesProvider != null \? resourcesProvider\.isDark\(\) : Theme\.isCurrentThemeDark\(\);(?=\s*if \(messageObject != null && !\(messageObject\.isOutOwner\(\) \|\| type == TYPE_CODE\))",
         after("\n        if (type == TYPE_REPLY && messageObject != null && org.telegram.messenger.MelgramConfig.get(org.telegram.messenger.MelgramConfig.NO_COLORED_REPLIES)) {\n"
               "            reversedOut = false; hasColor2 = hasColor3 = false; sponsored = false;\n"
               "            emojiDocumentId = 0; stickerDocumentId = 0;\n"
               "            if (emoji != null) emoji.set(0, true);\n"
               "            if (sticker != null) sticker.set(0, true);\n"
               "            boolean out = messageObject.isOutOwner();\n"
               "            color1 = color2 = color3 = Theme.getColor(out ? Theme.key_chat_outReplyLine : Theme.key_chat_inReplyLine, resourcesProvider);\n"
               "            nameColor = Theme.getColor(out ? Theme.key_chat_outReplyNameText : Theme.key_chat_inReplyNameText, resourcesProvider);\n"
               "            backgroundColor = Theme.multAlpha(color1, dark ? 0.12f : 0.10f);\n"
               "            if (messageObject.shouldDrawWithoutBackground()) { color1 = color2 = color3 = Color.WHITE; backgroundColor = Color.TRANSPARENT; nameColor = Theme.getColor(Theme.key_chat_stickerReplyNameText, resourcesProvider); }\n"
               "            emojiColor = getColor(); return nameColorAnimated.set(nameColor);\n"
               "        }")),
    ])
    # Telegram can temporarily mark an existing bot as unstarted if the first
    # cache load contains no messages. Reset that state when real history arrives.
    soft_feature("bot_start_existing", "убрать кнопку запуска в активном чате бота", [
        (ca,
         r"if \(did == dialog_id && !messages\.isEmpty\(\) && currentUser != null && \(bottomOverlayStartButton != null && bottomOverlayStartButton\.getVisibility\(\) == View\.VISIBLE\)\) \{",
         lambda m: "if (did == dialog_id && !messages.isEmpty() && currentUser != null && currentUser.bot\n"
                   "                && botUser != null && botUser.isEmpty() && chatMode == MODE_DEFAULT) {\n"
                   "            botUser = null;\n"
                   "            updateBottomOverlay();\n"
                   "        }\n        " + m.group(0)),
    ])
    # Keep only the local in-chat copy of deleted messages. Do not mutate
    # NotificationCenter arguments, Telegram storage or observers in other chats.
    # This is intentionally scoped to the ordinary, non-secret chat view.
    soft_feature("history_preserve_visible", "мгновенное сохранение удалённых сообщений в открытом чате", [
        (ca,
         r"ArrayList<Integer> markAsDeletedMessages = \(ArrayList<Integer>\) args\[0\];\s*\n\s*long channelId = \(Long\) args\[1\];",
         lambda m: m.group(0).replace(
             "ArrayList<Integer> markAsDeletedMessages = (ArrayList<Integer>) args[0];",
             "ArrayList<Integer> markAsDeletedMessages = org.telegram.messenger.MelgramHistory.preserveVisibleDeletes("
             "currentAccount, dialog_id, (Long)args[1], currentChat != null && ChatObject.isChannel(currentChat), "
             "chatMode == MODE_DEFAULT && currentEncryptedChat == null && !isThreadChat() && !isTopic "
             "&& !(Boolean)args[2] "
             "&& !(args.length > 4 && Boolean.TRUE.equals(args[4])) "
             "&& !(args.length > 6 && args[6] instanceof java.util.ArrayList && !((java.util.ArrayList<?>)args[6]).isEmpty()), "
             "(ArrayList<Integer>)args[0], this.messages);\n"
             "            boolean melgramPreservedAny = markAsDeletedMessages.size() < ((ArrayList<Integer>)args[0]).size();\n"
             "            if (melgramPreservedAny) {\n"
             "                for (Integer melgramId : (ArrayList<Integer>)args[0]) {\n"
             "                    if (markAsDeletedMessages.contains(melgramId)) continue;\n"
             "                    MessageObject melgramSelected = messagesDict[0].get(melgramId);\n"
             "                    if (melgramSelected != null && selectedMessagesIds[0].indexOfKey(melgramId) >= 0) {\n"
             "                        addToSelectedMessages(melgramSelected, false, false);\n"
             "                    }\n"
             "                }\n"
             "                if (selectedMessagesIds[0].size() + selectedMessagesIds[1].size() == 0) {\n"
             "                    hideActionMode();\n"
             "                } else if (actionBar != null && actionBar.isActionModeShowed()) {\n"
             "                    updateActionModeTitle();\n"
             "                }\n"
             "                org.telegram.ui.MelgramInlineMarkers.refresh(this.messages, fragmentView, currentAccount);\n"
             "            }")),
    ])
    # A retained-only deletion must not run Telegram's empty deletion path:
    # it clears unread anchors even when no message was actually removed.
    soft_feature("history_skip_empty_native_delete", "не вызывать пустое удаление Telegram для сохранённых сообщений", [
        (ca,
         r"processDeletedMessages\(markAsDeletedMessages, channelId, sent, !movedToScheduled\);",
         lambda m: "if (!melgramPreservedAny || !markAsDeletedMessages.isEmpty()) " + m.group(0)),
    ])
    # Deletion confirmation dismisses selection mode AFTER posting Telegram's
    # notification. Rebind again after dismissal to clear stale check circles.
    soft_feature("history_selection_cleanup", "снять галочки выбора после подтверждения удаления", [
        (ca,
         r"hideActionMode\(\);\s*updatePinnedMessageView\(true\);\s*\}, hideDimAfter \? \(\) -> dimBehindView\(false\) : null, themeDelegate\);",
         lambda m: m.group(0).replace(
             "updatePinnedMessageView(true);",
             "updatePinnedMessageView(true);\n"
             "            AndroidUtilities.runOnUIThread(() -> org.telegram.ui.MelgramInlineMarkers.refresh(this.messages, fragmentView, currentAccount), 160);")),
    ])
    soft_feature("double_tap", "двойное нажатие", [
        (ca, r"public boolean hasDoubleTap\(View view, int position\) \{\s*\n\s*if \(isQuickRepliesOrWelcomeMessagesMode\(\)\) return false;",
         after("""
            if (view instanceof ChatMessageCell && ((ChatMessageCell) view).getPrimaryMessageObject() != null) {
                final MessageObject melgramMsg = ((ChatMessageCell) view).getPrimaryMessageObject();
                final int melgramTap = %(mc)s.doubleTapAction(melgramMsg.isOut());
                if (melgramTap != %(mc)s.TAP_REACTION) {
                    if (melgramTap == %(mc)s.TAP_NONE || melgramMsg.isDateObject || melgramMsg.isSponsored() || melgramMsg.getId() <= 0 || actionBar.isActionModeShowed() || isInScheduleMode()) return false;
                    if (melgramTap == %(mc)s.TAP_EDIT) return melgramMsg.canEditMessage(currentChat);
                    if (melgramTap == %(mc)s.TAP_COPY) return melgramMsg.messageOwner != null && !TextUtils.isEmpty(melgramMsg.messageOwner.message) && !isPeerNoForwards() && !melgramMsg.messageOwner.noforwards;
                    return !(melgramMsg.messageOwner != null && melgramMsg.messageOwner.noforwards) && (currentChat == null || ChatObject.canSendMessages(currentChat) && !(ChatObject.isChannel(currentChat) && !currentChat.megagroup && !ChatObject.canPost(currentChat)));
                }
            }""" % {"mc": MC})),
        (ca, r"public void onDoubleTap\(View view, int position, float x, float y\) \{\s*\n\s*if \(getParentActivity\(\) == null \|\| isSecretChat\(\) \|\| isInScheduleMode\(\) \|\| isInPreviewMode\(\) \|\| isQuickRepliesOrWelcomeMessagesMode\(\)\) \{\s*\n\s*return;\s*\n\s*\}",
         after("""
            if (view instanceof ChatMessageCell && ((ChatMessageCell) view).getPrimaryMessageObject() != null) {
                final MessageObject melgramMsg = ((ChatMessageCell) view).getPrimaryMessageObject();
                final int melgramTap = %(mc)s.doubleTapAction(melgramMsg.isOut());
                if (melgramTap != %(mc)s.TAP_REACTION) {
                    if (melgramTap == %(mc)s.TAP_NONE) return;
                    selectedObject = melgramMsg;
                    selectedObjectGroup = getValidGroupedMessage(melgramMsg);
                    selectedObjectToEditCaption = null;
                    processSelectedOption(melgramTap == %(mc)s.TAP_REPLY ? OPTION_REPLY : melgramTap == %(mc)s.TAP_COPY ? OPTION_COPY : OPTION_EDIT);
                    return;
                }
            }""" % {"mc": MC})),
    ])
    soft_feature("message_menu", "пункты в меню сообщения", [
        (ca, r"if \(canForward\) \{\s*\n\s*items\.add\(LocaleController\.getString\(R\.string\.Forward\)\);\s*\n\s*options\.add\(OPTION_FORWARD\);\s*\n\s*icons\.add\(R\.drawable\.msg_forward\);\s*\n\s*\}",
         after("\n                org.telegram.ui.MelgramChatTools.addOptions(message, canForward, noforwardsOrPaidMedia, items, options, icons);")),
        (ca, r"private void processSelectedOption\(int option\) \{\s*\n\s*if \(selectedObject == null \|\| getParentActivity\(\) == null\) \{\s*\n\s*return;\s*\n\s*\}",
         after("""
        if (option == org.telegram.ui.MelgramChatTools.OPTION_FORWARD_NOQUOTE) {
            processSelectedOption(OPTION_FORWARD);
            %(mc)s.requestForwardNoQuote();
            return;
        }
        if (org.telegram.ui.MelgramChatTools.handleOption(this, option, selectedObject)) {
            selectedObject = null;
            selectedObjectGroup = null;
            selectedObjectToEditCaption = null;
            closeMenu(true);
            return;
        }""" % {"mc": MC})),
        (ca, r"case OPTION_FORWARD: \{\s*\n", after("                %s.clearForwardNoQuote();\n" % MC)),
        (ca, r"public boolean didSelectDialogs\(DialogsActivity fragment, ArrayList<MessagesStorage\.TopicKey> dids, CharSequence message, boolean param, boolean notify, int scheduleDate, int scheduleRepeatPeriod, TopicsFragment topicsFragment\) \{\s*\n\s*if \(\(messagePreviewParams == null[^\n]*\n\s*return false;\s*\n\s*\}",
         after("\n        final boolean melgramNoQuote = %s.takeForwardNoQuote() && forwardingMessage != null;" % MC)),
        (ca, r"getSendMessagesHelper\(\)\.sendMessage\(fmessages, did, false, false, notify, scheduleDate, scheduleRepeatPeriod, null, -1",
         lambda m: "getSendMessagesHelper().sendMessage(fmessages, did, melgramNoQuote, false, notify, scheduleDate, scheduleRepeatPeriod, null, -1"),
        (ca, r"chatActivity\.showFieldPanelForForward\(true, fmessages\);",
         lambda m: "%s.setPanelNoQuote(melgramNoQuote);\n                        " % MC + m.group(0)),
        (ca, r"\} else \{\s*\n\s*showFieldPanelForForward\(true, fmessages\);",
         lambda m: m.group(0).replace("showFieldPanelForForward(true, fmessages);", "%s.setPanelNoQuote(melgramNoQuote);\n                    showFieldPanelForForward(true, fmessages);" % MC)),
        (ca, r"messagePreviewParams\.updateForward\(messageObjectsToForward, dialog_id\);",
         after("\n                if (%s.takePanelNoQuote() && messagePreviewParams != null) messagePreviewParams.hideForwardSendersName = true;" % MC)),
    ])
    pa = J + "ui/ProfileActivity.java"
    pid = "org.telegram.ui.MelgramProfileId"
    soft_feature("profile_id", "ID в профиле", [
        (pa, r"private int usernameRow;", after("\n    private int melgramIdRow = -1;")),
        (pa, r"\n(\s*)usernameRow = -1;", lambda m: m.group(0) + "\n" + m.group(1) + "melgramIdRow = -1;"),
        (pa, r"if \(user != null && username != null\) \{\s*\n\s*usernameRow = rowCount\+\+;\s*\n\s*\}",
         after("\n                if (%s.showProfileId()) melgramIdRow = rowCount++;" % MC)),
        (pa, r"if \(chatInfo != null && \(!TextUtils\.isEmpty\(chatInfo\.about\) \|\| chatInfo\.location instanceof (?:TLRPC\.TL_channelLocation|TLGen_ChannelLocation_channelLocation)\) \|\| ChatObject\.isPublic\(currentChat\)\) \{",
         lambda m: m.group(0).replace("if (chatInfo != null", "if (%s.showProfileId() || chatInfo != null" % MC, 1)),
        (pa, r"if \(ChatObject\.isPublic\(currentChat\)\) \{\s*\n\s*usernameRow = rowCount\+\+;\s*\n\s*\}",
         after("\n                if (%s.showProfileId()) melgramIdRow = rowCount++;" % MC)),
        (pa, r"\} else if \(position == phoneRow \|\| position == locationRow \|\| position == numberRow \|\| position == birthdayRow\) \{",
         lambda m: m.group(0).replace("position == birthdayRow)", "position == birthdayRow || position == melgramIdRow)")),
        (pa, r"boolean containsGift = false;\s*\n\s*if \(position == birthdayRow\) \{",
         lambda m: m.group(0).replace("if (position == birthdayRow) {",
             "if (position == melgramIdRow) {\n                        %s.bind(detailCell, currentAccount, userId, chatId);\n                    } else if (position == birthdayRow) {" % pid)),
        (pa, r"\} else if \(position == usernameRow\) \{\s*\n\s*processOnClickOrPress\(position, view, x, y\);",
         lambda m: "} else if (position == melgramIdRow) {\n                %s.copy(ProfileActivity.this, userId, chatId);\n            " % pid + m.group(0)),
    ])
    au = J + "messenger/AndroidUtilities.java"
    soft_feature("rich_paste", "вставка с форматированием", [
        (au, r"public static boolean addToClipboard\(CharSequence plain, String html\) \{",
         after("\n        org.telegram.messenger.MelgramClipboard.remember(plain, html);")),
        (au, r'android\.content\.ClipData clip = android\.content\.ClipData\.newHtmlText\("label", str, CustomHtml\.toHtml\(\(Spanned\) str\)\);',
         lambda m: 'String melgramHtml = CustomHtml.toHtml((Spanned) str);\n                org.telegram.messenger.MelgramClipboard.remember(str, melgramHtml);\n                android.content.ClipData clip = android.content.ClipData.newHtmlText("label", str, melgramHtml);'),
        (J + "ui/Components/EditTextCaption.java", r"\n([ \t]*)@Override\s*\n\s*public boolean onTextContextMenuItem\(int id\) \{",
         lambda m: "\n" + m.group(1) + "@Override\n" + m.group(1) + "public android.view.inputmethod.InputConnection onCreateInputConnection(android.view.inputmethod.EditorInfo outAttrs) {\n"
                   + m.group(1) + "    return org.telegram.messenger.MelgramClipboard.wrap(this, super.onCreateInputConnection(outAttrs));\n" + m.group(1) + "}\n" + m.group(0)),
    ])
    soft_feature("battery_stats", "статистика батареи", [
        (J + "tgnet/ConnectionsManager.java", r"public static void onUnparsedMessageReceived\(long address, final int currentAccount, long messageId\) \{",
         after("\n        org.telegram.messenger.MelgramBattery.onUpdate(currentAccount);")),
    ])
    soft_feature("tablet_mode", "режим планшета", [
        (J + "messenger/AndroidUtilities.java", r"public static boolean isTabletForce\(\) \{",
         after("\n        int melgramTablet = %s.tabletMode();\n"
               "        if (melgramTablet != %s.TABLET_AUTO) return melgramTablet == %s.TABLET_ON;" % (MC, MC, MC))),
    ])


ICON_TITLES = ["Голубая", "Новогодняя", "Чикенбургер", "Мику и ретро-ПК", "Улыбка", "Банан-тюлень", "Ооо бля", "Подсолнухи"]


def patch_icon_set():
    """Built-in launcher icons, switchable in Telegram's own icon picker and in Melgram."""
    count = len(ICON_TITLES)
    enum = "".join('        MELGRAM_%d("MelgramIcon%d", R.mipmap.melgram_icon_%d_bg, R.drawable.melgram_transparent, R.string.AppIconMelgram%d),\n'
                   % (n, n, n, n) for n in range(1, count + 1)).rstrip(",\n") + ";"
    aliases = "".join(
        '        <activity-alias\n'
        '            android:enabled="false"\n'
        '            android:name="org.telegram.messenger.MelgramIcon%d"\n'
        '            android:targetActivity="org.telegram.ui.LaunchActivity"\n'
        '            android:icon="@mipmap/melgram_icon_%d"\n'
        '            android:roundIcon="@mipmap/melgram_icon_%d_round"\n'
        '            android:exported="true">\n'
        '            <intent-filter>\n'
        '                <action android:name="android.intent.action.MAIN" />\n'
        '                <category android:name="android.intent.category.LAUNCHER" />\n'
        '                <category android:name="android.intent.category.MULTIWINDOW_LAUNCHER" />\n'
        '            </intent-filter>\n'
        '            <meta-data android:name="android.app.shortcuts" android:resource="@xml/shortcuts" />\n'
        '        </activity-alias>\n\n' % (n, n, n) for n in range(1, count + 1))
    strings = "".join('    <string name="AppIconMelgram%d">%s</string>\n' % (n, t) for n, t in enumerate(ICON_TITLES, start=1))
    lic = J + "ui/LauncherIconController.java"
    soft_feature("icon_set", "встроенные иконки (%d шт.)" % count, [
        # default entry shows the Melgram picture; Telegram's own logo variants are replaced by ours
        (lic, r'DEFAULT\("DefaultIcon", R\.drawable\.icon_background_sa, R\.mipmap\.icon_foreground_sa, R\.string\.AppIconDefault\),',
         lambda m: 'DEFAULT("DefaultIcon", R.mipmap.melgram_icon_bg, R.drawable.melgram_transparent, R.string.AppIconDefault),'),
        (lic, r'(?s)\n(\s*)VINTAGE\(.*?\);', lambda m: "\n" + enum),
        ("TMessagesProj/src/main/AndroidManifest.xml", r'\n(\s*)<activity-alias\s*\n\s*android:enabled="true"\s*\n\s*android:name="org\.telegram\.messenger\.DefaultIcon"',
         lambda m: "\n" + aliases + m.group(0).lstrip("\n")),
        ("TMessagesProj/src/main/res/values/strings.xml", r"</resources>\s*$", lambda m: strings + "</resources>\n"),
    ])


def main():
    check_inputs()
    print("[melgram] исходники: " + SRC)
    patch_accounts()
    patch_identity()
    patch_gradle_compat()
    patch_abis()
    patch_icon()
    adapt_generated_tl()
    patch_icon_set()
    patch_features()
    patch_updates()
    if DISABLED:
        print("[melgram] пропущены функции: " + ", ".join(DISABLED))
    print("\n[melgram] Готово: %s, пакет %s, аккаунтов: %d" % (NAME, PKG, ACCOUNTS))


if __name__ == "__main__":
    main()
