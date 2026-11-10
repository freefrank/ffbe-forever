#!/usr/bin/env python3
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile

import re

SRC_APK = "release/exvius-offline-v0.1.24.apk"
KEYSTORE = "/Users/frost/Documents/Games/FFBE/exvius-offline/local-signing.keystore"
ZIPALIGN = "/opt/homebrew/share/android-commandlinetools/build-tools/34.0.0/zipalign"
APKSIGNER = "/opt/homebrew/share/android-commandlinetools/build-tools/34.0.0/apksigner"
JAVA_HOME = "/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"

os.environ["JAVA_HOME"] = JAVA_HOME
os.environ["PATH"] = f"{JAVA_HOME}/bin:/opt/homebrew/share/android-commandlinetools/build-tools/34.0.0:{os.environ.get('PATH', '')}"

old_guard = b'if(j){let w,E=!1,I=new NativeCallback(function(o0,m0,C0){return o0.isNull()?(E||(i0("ANDROID_INVALID_REGION_PARCEL_REJECTED"),E=!0),-22):w(o0,m0,C0)},"int",["pointer","pointer","pointer"]);w=new NativeFunction(Interceptor.replaceFast(j,I),"int",["pointer","pointer","pointer"],{exceptions:"propagate"}),r0.push(I),i0("ANDROID_REGION_PARCEL_GUARD_READY")}'
new_guard = b'if(j)try{let w,E=!1,I=new NativeCallback(function(o0,m0,C0){return o0.isNull()?(E||(i0("ANDROID_INVALID_REGION_PARCEL_REJECTED"),E=!0),-22):w(o0,m0,C0)},"int",["pointer","pointer","pointer"]);w=new NativeFunction(Interceptor.replaceFast(j,I),"int",["pointer","pointer","pointer"],{exceptions:"propagate"}),r0.push(I),i0("ANDROID_REGION_PARCEL_GUARD_READY")}catch(e){i0("ANDROID_REGION_PARCEL_GUARD_SKIPPED")}'

def compile_local_runtime_dex() -> bytes:
    stubs_dir = "scratch/stubs"
    classes_dir = "scratch/classes"
    dex_out_dir = "scratch/dex_out"

    for d in [classes_dir, dex_out_dir]:
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)

    javac = f"{JAVA_HOME}/bin/javac"
    android_jar = "/opt/homebrew/share/android-commandlinetools/platforms/android-33/android.jar"
    d8 = "/opt/homebrew/bin/d8"

    java_srcs = [
        "scratch/stubs/com/exvius/local/BuildConfig.java",
        "scratch/stubs/com/chaquo/python/PyObject.java",
        "scratch/stubs/com/chaquo/python/Python.java",
        "scratch/stubs/com/chaquo/python/android/AndroidPlatform.java",
        "source/memorial/android/src/main/java/com/exvius/local/DataDownloadActivity.java",
        "source/memorial/android/src/main/java/com/exvius/local/DataPack.java",
        "source/memorial/android/src/main/java/com/exvius/local/DataUpdates.java",
        "source/memorial/android/src/main/java/com/exvius/local/GameAssets.java",
        "source/memorial/android/src/main/java/com/exvius/local/LocalCocosTasks.java",
        "source/memorial/android/src/main/java/com/exvius/local/LocalGameBridge.java",
        "source/memorial/android/src/main/java/com/exvius/local/LocalGameConnection.java",
        "source/memorial/android/src/main/java/com/exvius/local/LocalGameProvider.java",
    ]

    cmd_javac = [
        javac, "-source", "8", "-target", "8",
        "-cp", f"{android_jar}:{stubs_dir}",
        "-d", classes_dir
    ] + java_srcs
    subprocess.check_call(cmd_javac)

    class_files = []
    for root, dirs, files in os.walk(os.path.join(classes_dir, "com/exvius/local")):
        for f in files:
            if f.endswith(".class"):
                class_files.append(os.path.join(root, f))

    cmd_d8 = [d8, "--min-api", "24", "--output", dex_out_dir] + class_files
    env = os.environ.copy()
    env["JAVA_HOME"] = JAVA_HOME
    subprocess.check_call(cmd_d8, env=env)

    dex_file = os.path.join(dex_out_dir, "classes.dex")
    with open(dex_file, "rb") as f:
        data = f.read()
    print(f"  [+] Successfully compiled and DEXed local runtime ({len(data)} bytes)")
    return data

def compile_test_init_dex() -> bytes:
    classes_dir = "scratch/classes_init"
    dex_out_dir = "scratch/dex_out_init"
    for d in [classes_dir, dex_out_dir]:
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d, exist_ok=True)
    javac = f"{JAVA_HOME}/bin/javac"
    android_jar = "/opt/homebrew/share/android-commandlinetools/platforms/android-33/android.jar"
    d8 = "/opt/homebrew/bin/d8"
    subprocess.check_call([
        javac, "-source", "8", "-target", "8",
        "-cp", android_jar,
        "-d", classes_dir,
        "source/exvius/android/TestInitProvider.java",
    ])
    class_file = os.path.join(classes_dir, "com/exvius/offline/test/TestInitProvider.class")
    env = os.environ.copy()
    env["JAVA_HOME"] = JAVA_HOME
    subprocess.check_call([d8, "--min-api", "24", "--output", dex_out_dir, class_file], env=env)
    with open(os.path.join(dex_out_dir, "classes.dex"), "rb") as f:
        data = f.read()
    print(f"  [+] Successfully compiled and DEXed TestInitProvider ({len(data)} bytes)")
    return data

def patch_apk(out_apk_path: str, include_bonus: bool = False, branch: str = "main", modern_home: bool = False):
    print(f"[*] Building {out_apk_path} (bonus={include_bonus}, branch={branch}, modern_home={modern_home})...")
    unaligned = out_apk_path + ".unaligned"
    
    with open("source/memorial/android/src/main/python/android_game.py", "rb") as f:
        android_game_bytes = f.read()
    with open("source/server/ffbe_crypto.py", "rb") as f:
        ffbe_crypto_bytes = f.read()
    with open("source/server/offline_menu.py", "rb") as f:
        offline_menu_bytes = f.read()
    with open("source/server/ffbe_player.py", "rb") as f:
        ffbe_player_bytes = f.read()
    with open("source/server/ffbe_gacha.py", "rb") as f:
        ffbe_gacha_bytes = f.read()
    with open("source/server/gacha_rates.py", "rb") as f:
        gacha_rates_bytes = f.read()
    with open("source/server/gacha_archive.py", "rb") as f:
        gacha_archive_bytes = f.read()
    with open("source/server/capture_server.py", "rb") as f:
        capture_server_bytes = f.read()
    with open("source/server/gacha_authored.json", "rb") as f:
        gacha_authored_bytes = f.read()
    with open("source/server/seasons.json", "rb") as f:
        seasons_bytes = f.read()
    with open("source/server/global_bundles.json", "rb") as f:
        global_bundles_bytes = f.read()
    with open("source/server/player_state.py", "rb") as f:
        player_state_bytes = f.read()
    with open("source/server/ffbe_friends.py", "rb") as f:
        ffbe_friends_bytes = f.read()
    with open("source/server/friends.yaml", "rb") as f:
        friends_yaml_bytes = f.read()
    with open("source/server/exvius_shop_catalogue.py", "rb") as f:
        shop_catalogue_bytes = f.read()
    with open("source/server/exvius_actions_shops.py", "rb") as f:
        actions_shops_bytes = f.read()
    with open("source/server/exvius_actions.py", "rb") as f:
        exvius_actions_bytes = f.read()
    with open("source/server/battle_content.py", "rb") as f:
        battle_content_bytes = f.read()
    with open("source/server/content/permanent_shops.json", "rb") as f:
        permanent_shops_bytes = f.read()
    with open("source/server/exvius_repeat.py", "rb") as f:
        exvius_repeat_bytes = f.read()
    with open("source/server/ffbe_battle.py", "rb") as f:
        ffbe_battle_bytes = f.read()
    with open("source/server/ffbe_config.py", "rb") as f:
        ffbe_config_bytes = f.read()
    with open("source/server/local_game.py", "rb") as f:
        local_game_bytes = f.read()
    with open("source/server/data_paths.py", "rb") as f:
        data_paths_bytes = f.read()
    with open("source/server/season.py", "rb") as f:
        season_bytes = f.read()
    with open("source/server/exvius_config.py", "rb") as f:
        exvius_config_bytes = f.read()
    with open("source/server/settings_ui.py", "rb") as f:
        settings_ui_bytes = f.read()
    custom_settings_bytes = b"{}"
    if os.path.exists("source/server/custom_settings.json"):
        with open("source/server/custom_settings.json", "rb") as f:
            custom_settings_bytes = f.read()
    with open("source/server/ffbe_state.py", "rb") as f:
        ffbe_state_content = f.read().decode("utf-8")
        
    if branch != "main":
        android_game_bytes = android_game_bytes.replace(
            b"clbng28/exvius-live-feed/main/patches/manifest.json",
            f"clbng28/exvius-live-feed/{branch}/patches/manifest.json".encode("utf-8")
        )
        ffbe_state_content = ffbe_state_content.replace(
            "clbng28/exvius-live-feed/main/mailbox.json",
            f"clbng28/exvius-live-feed/{branch}/mailbox.json"
        )

    if not include_bonus:
        offline_menu_content = offline_menu_bytes.decode("utf-8")
        offline_menu_content = offline_menu_content.replace(
            "fresh.currencies['lapis_free'] = 9000000",
            "fresh.currencies['lapis_free'] = 0"
        ).replace(
            "fresh.currencies['gil'] = 100000000",
            "fresh.currencies['gil'] = 0"
        ).replace(
            "fresh.data.setdefault('meta', {})['starter_9m_lapis_granted'] = True",
            "fresh.data.setdefault('meta', {})['starter_9m_lapis_granted'] = False"
        ).replace(
            "fresh.data.setdefault('meta', {})['starter_100m_gil_granted'] = True",
            "fresh.data.setdefault('meta', {})['starter_100m_gil_granted'] = False"
        )
        offline_menu_bytes = offline_menu_content.encode("utf-8")

    ffbe_state_bytes = ffbe_state_content.encode("utf-8")

    with zipfile.ZipFile(SRC_APK, "r") as zin:
        old_app_imy = zin.read("assets/chaquopy/app.imy")
        app_buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(old_app_imy), "r") as azin, zipfile.ZipFile(app_buf, "w") as azout:
            existing_names = set(azin.namelist())
            for ainfo in azin.infolist():
                fname = ainfo.filename
                # Replace with our updated python files
                if fname in ("ffbe_crypto.pyc", "ffbe_crypto.py"):
                    info = zipfile.ZipInfo("ffbe_crypto.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_crypto_bytes)
                elif fname in ("ffbe_state.pyc", "ffbe_state.py"):
                    info = zipfile.ZipInfo("ffbe_state.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_state_bytes)
                elif fname in ("ffbe_player.pyc", "ffbe_player.py"):
                    info = zipfile.ZipInfo("ffbe_player.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_player_bytes)
                elif fname in ("ffbe_gacha.pyc", "ffbe_gacha.py"):
                    info = zipfile.ZipInfo("ffbe_gacha.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_gacha_bytes)
                elif fname in ("player_state.pyc", "player_state.py"):
                    info = zipfile.ZipInfo("player_state.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, player_state_bytes)
                elif fname in ("ffbe_friends.pyc", "ffbe_friends.py"):
                    info = zipfile.ZipInfo("ffbe_friends.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_friends_bytes)
                elif fname == "friends.yaml":
                    info = zipfile.ZipInfo("friends.yaml", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, friends_yaml_bytes)
                elif fname in ("exvius_shop_catalogue.pyc", "exvius_shop_catalogue.py"):
                    info = zipfile.ZipInfo("exvius_shop_catalogue.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, shop_catalogue_bytes)
                elif fname in ("exvius_actions_shops.pyc", "exvius_actions_shops.py"):
                    info = zipfile.ZipInfo("exvius_actions_shops.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, actions_shops_bytes)
                elif fname in ("exvius_actions.pyc", "exvius_actions.py"):
                    info = zipfile.ZipInfo("exvius_actions.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, exvius_actions_bytes)
                elif fname in ("battle_content.pyc", "battle_content.py"):
                    info = zipfile.ZipInfo("battle_content.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, battle_content_bytes)
                elif fname == "content/permanent_shops.json":
                    info = zipfile.ZipInfo("content/permanent_shops.json", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, permanent_shops_bytes)
                elif fname in ("exvius_repeat.pyc", "exvius_repeat.py"):
                    info = zipfile.ZipInfo("exvius_repeat.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, exvius_repeat_bytes)
                elif fname in ("ffbe_battle.pyc", "ffbe_battle.py"):
                    info = zipfile.ZipInfo("ffbe_battle.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_battle_bytes)
                elif fname in ("ffbe_config.pyc", "ffbe_config.py"):
                    info = zipfile.ZipInfo("ffbe_config.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, ffbe_config_bytes)
                elif fname in ("android_game.pyc", "android_game.py"):
                    info = zipfile.ZipInfo("android_game.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, android_game_bytes)
                elif fname in ("offline_menu.pyc", "offline_menu.py"):
                    info = zipfile.ZipInfo("offline_menu.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, offline_menu_bytes)
                elif fname in ("gacha_rates.pyc", "gacha_rates.py"):
                    info = zipfile.ZipInfo("gacha_rates.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, gacha_rates_bytes)
                elif fname in ("gacha_archive.pyc", "gacha_archive.py"):
                    info = zipfile.ZipInfo("gacha_archive.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, gacha_archive_bytes)
                elif fname in ("capture_server.pyc", "capture_server.py"):
                    info = zipfile.ZipInfo("capture_server.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, capture_server_bytes)
                elif fname in ("local_game.pyc", "local_game.py"):
                    info = zipfile.ZipInfo("local_game.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, local_game_bytes)
                elif fname in ("data_paths.pyc", "data_paths.py"):
                    info = zipfile.ZipInfo("data_paths.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, data_paths_bytes)
                elif fname in ("season.pyc", "season.py"):
                    info = zipfile.ZipInfo("season.py", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, season_bytes)
                elif fname == "gacha_authored.json":
                    info = zipfile.ZipInfo("gacha_authored.json", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, gacha_authored_bytes)
                elif fname == "seasons.json":
                    info = zipfile.ZipInfo("seasons.json", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, seasons_bytes)
                elif fname == "global_bundles.json":
                    info = zipfile.ZipInfo("global_bundles.json", date_time=ainfo.date_time)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    azout.writestr(info, global_bundles_bytes)
                else:
                    cp = zipfile.ZipInfo(fname, date_time=ainfo.date_time)
                    cp.compress_type = ainfo.compress_type
                    azout.writestr(cp, azin.read(fname))
            if "android_game.py" not in existing_names and "android_game.pyc" not in existing_names:
                info = zipfile.ZipInfo("android_game.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, android_game_bytes)
            if "offline_menu.py" not in existing_names and "offline_menu.pyc" not in existing_names:
                info = zipfile.ZipInfo("offline_menu.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, offline_menu_bytes)
            if "gacha_rates.py" not in existing_names and "gacha_rates.pyc" not in existing_names:
                info = zipfile.ZipInfo("gacha_rates.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, gacha_rates_bytes)
            if "gacha_archive.py" not in existing_names and "gacha_archive.pyc" not in existing_names:
                info = zipfile.ZipInfo("gacha_archive.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, gacha_archive_bytes)
            if "capture_server.py" not in existing_names and "capture_server.pyc" not in existing_names:
                info = zipfile.ZipInfo("capture_server.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, capture_server_bytes)
            if "local_game.py" not in existing_names and "local_game.pyc" not in existing_names:
                info = zipfile.ZipInfo("local_game.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, local_game_bytes)
            if "data_paths.py" not in existing_names and "data_paths.pyc" not in existing_names:
                info = zipfile.ZipInfo("data_paths.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, data_paths_bytes)
            if "season.py" not in existing_names and "season.pyc" not in existing_names:
                info = zipfile.ZipInfo("season.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, season_bytes)
            if "gacha_authored.json" not in existing_names:
                info = zipfile.ZipInfo("gacha_authored.json")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, gacha_authored_bytes)
            if "seasons.json" not in existing_names:
                info = zipfile.ZipInfo("seasons.json")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, seasons_bytes)
            if "global_bundles.json" not in existing_names:
                info = zipfile.ZipInfo("global_bundles.json")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, global_bundles_bytes)
            if "exvius_config.py" not in existing_names and "exvius_config.pyc" not in existing_names:
                info = zipfile.ZipInfo("exvius_config.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, exvius_config_bytes)
            if "settings_ui.py" not in existing_names and "settings_ui.pyc" not in existing_names:
                info = zipfile.ZipInfo("settings_ui.py")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, settings_ui_bytes)
            if "custom_settings.json" not in existing_names:
                info = zipfile.ZipInfo("custom_settings.json")
                info.compress_type = zipfile.ZIP_DEFLATED
                azout.writestr(info, custom_settings_bytes)
            edition_bytes = json.dumps({"edition": "bonus" if include_bonus else "standard", "starter_bonus": include_bonus}).encode("utf-8")
            info = zipfile.ZipInfo("edition.json")
            info.compress_type = zipfile.ZIP_DEFLATED
            azout.writestr(info, edition_bytes)

        new_app_imy = app_buf.getvalue()
        new_app_sha1 = hashlib.sha1(new_app_imy).hexdigest()
        build_json = json.loads(zin.read("assets/chaquopy/build.json").decode("utf-8"))
        build_json["assets"]["app.imy"] = new_app_sha1
        build_json["extract_packages"] = ["*"]
        new_build_json = json.dumps(build_json, indent=4).encode("utf-8")

        new_classes7_dex = compile_local_runtime_dex()
        new_classes4_dex = compile_test_init_dex()

        with zipfile.ZipFile(unaligned, "w") as zout:
            for info in zin.infolist():
                if info.filename.startswith("META-INF/"):
                    continue
                data = zin.read(info.filename)
                compress_type = info.compress_type
                if info.filename == "lib/arm64-v8a/libgame.so":
                    so = bytearray(data)
                    # 1. Neutralize FirebaseWrap::initialize (0x1f0f164) with mov w0, #0; ret
                    if so[0x1f0f164:0x1f0f164+8] == bytes.fromhex('ff4306d1fc6714a9'):
                        so[0x1f0f164:0x1f0f164+8] = b'\x00\x00\x80\x52\xc0\x03\x5f\xd6'
                    # 2. Neutralize firebase::messaging::Initialize (0x293d168) with ret
                    if so[0x293d168:0x293d168+4] == bytes.fromhex('ff0302d1'):
                        so[0x293d168:0x293d168+4] = b'\xc0\x03\x5f\xd6'
                    # 3. Neutralize firebase::messaging::Initialize (0x293d164) with ret
                    if so[0x293d164:0x293d164+4] == bytes.fromhex('534ea817'):
                        so[0x293d164:0x293d164+4] = b'\xc0\x03\x5f\xd6'
                    data = bytes(so)
                    print("  [+] Successfully neutralized native Firebase startup in libgame.so")
                elif info.filename == "lib/arm64-v8a/libexviustest.js.so":
                    sep = b"\xe2\x9c\x84\n"
                    hdr, body = data.split(sep, 1)

                    # 1. Polyfill Module.getGlobalExportByName so early calls to __android_log_write, socket, open, read, close work on emulators/Houdini
                    polyfill = b'''(function(){try{let _og=Module.getGlobalExportByName?Module.getGlobalExportByName.bind(Module):null;Module.getGlobalExportByName=function(name){for(let m of["liblog.so","libc.so","libdl.so"]){try{let mod=Process.findModuleByName(m);if(mod){let exp=mod.findExportByName(name);if(exp)return exp;}}catch(e){}try{let exp=Module.findExportByName(m,name);if(exp)return exp;}catch(e){}}try{let exp=Module.findExportByName(null,name);if(exp)return exp;}catch(e){}try{return _og?_og(name):null;}catch(e){return null;}};}catch(e){}})();\n'''
                    body = polyfill + body
                    print("  [+] Successfully injected Module.getGlobalExportByName polyfill in libexviustest.js.so")

                    # 2. Guard socket attachment so it never throws if socket lookup returns null
                    broken_socket = b'n0.push(Interceptor.attach(m,{onEnter(b){let y=b[0].toInt32();'
                    fixed_socket = b'm&&n0.push(Interceptor.attach(m,{onEnter(b){let y=b[0].toInt32();'
                    if broken_socket in body:
                        body = body.replace(broken_socket, fixed_socket, 1)
                        print("  [+] Successfully guarded socket attachment in libexviustest.js.so")

                    body, count = re.subn(
                        rb'(let \w+=Process\.findModuleByName\("libbinder_ndk\.so"\)\?\.findExportByName\("AParcel_readInt32Array"\);if\()(\w+)(\)\{)',
                        rb'\1false&&\2\3',
                        body,
                        count=1
                    )
                    if count > 0:
                        print("  [+] Successfully disabled AParcel_readInt32Array guard in libexviustest.js.so")
                    elif old_guard in body:
                        body = body.replace(old_guard, new_guard, 1)
                    broken_loader = b'for(let b of["android_dlopen_ext","dlopen"]){let O=Module.getGlobalExportByName(b);O&&t0.push(Interceptor.attach(O,{onEnter(H){let v=H[0].isNull()?"":H[0].readUtf8String();this.game=v.endsWith("libgame.so"),v==="libaudioclientimpl.so"&&(H[0]=Y)},onLeave(H){this.game&&!H.isNull()&&D()}}))}'
                    fixed_loader = b'let _l=Process.findModuleByName("linker64")||Process.findModuleByName("linker");for(let b of["__loader_android_dlopen_ext","__loader_dlopen"]){let O=_l?.findExportByName(b)||Module.findGlobalExportByName(b);O&&t0.push(Interceptor.attach(O,{onEnter(H){let v=H[0].isNull()?"":H[0].readUtf8String();this.game=v.endsWith("libgame.so"),v==="libaudioclientimpl.so"&&(H[0]=Y)},onLeave(H){this.game&&!H.isNull()&&D()}}))}'
                    v24_loader = b'let L=Process.findModuleByName("linker64")||Process.findModuleByName("linker"),a0=b=>{let y=L&&L.findExportByName?L.findExportByName(b):null;return y||(Module.findGlobalExportByName?Module.findGlobalExportByName(b):null)};for(let b of["__loader_dlopen","__loader_android_dlopen_ext"]){let y=a0(b);if(!y){j("STARTUP_LOADER_HOOK_UNAVAILABLE symbol="+b);continue}n0.push(Interceptor.attach(y,{onEnter(D){let T=D[0].isNull()?"":D[0].readUtf8String();this.game=T.endsWith("libgame.so"),T==="libaudioclientimpl.so"&&(D[0]=z)},onLeave(D){this.game&&!D.isNull()&&M()}})),j("STARTUP_LOADER_HOOK_READY symbol="+b)}M(),j("initialized stage="+a+" speed="+t)}};'
                    v24_loader_fixed = (
                        b"let L=null;try{L=Process.findModuleByName(\"/system/bin/linker64\")||Process.findModuleByName(\"linker64\")||Process.findModuleByName(\"linker\")}catch(e){}"
                        b"let g=(m,b)=>{try{let mod=Process.findModuleByName(m);if(mod){let y=mod.findExportByName(b);if(y)return y}}catch(e){}"
                        b"try{let y=Module.findExportByName(m,b);if(y)return y}catch(e){}"
                        b"try{let y=Module.getGlobalExportByName(b);if(y)return y}catch(e){}return null},"
                        b"a0=b=>{try{if(L&&L.findExportByName){let y=L.findExportByName(b);if(y)return y}}catch(e){}try{let y=Module.findExportByName(null,b);if(y)return y}catch(e){}return null},"
                        b"_h=0;"
                        b"for(let sym of[\"__loader_dlopen\",\"__loader_android_dlopen_ext\"]){"
                        b"let y=a0(sym);"
                        b"if(y){try{n0.push(Interceptor.attach(y,{"
                        b"onEnter(D){try{let T=D[0].isNull()?\"\":D[0].readUtf8String();this.game=T.endsWith(\"libgame.so\");if(T===\"libaudioclientimpl.so\")D[0]=z}catch(e){}},"
                        b"onLeave(D){try{if(this.game&&!D.isNull())M()}catch(e){}}"
                        b"}));j(\"STARTUP_LOADER_HOOK_READY symbol=\"+sym);_h++}catch(e){}}"
                        b"}"
                        b"if(_h===0)j(\"STARTUP_LOADER_HOOK_UNAVAILABLE\");"
                        b"function _gvm(vm){}"
                        b"M(),j(\"initialized stage=\"+a+\" speed=\"+t)}};"
                    )
                    old_m = b'function M(){if(l)return;let b=Process.findModuleByName("libgame.so");if(!b)return;if(!Ze)'
                    new_m = (
                        b'function M(){if(l)return;let b=Process.findModuleByName("libgame.so");if(!b)return;l=!0;j("INSTALL_GAME_HOOK_TRIGGERED base="+b.base);'
                        b'if(false)'
                    )
                    if old_m in body:
                        body = body.replace(old_m, new_m, 1)
                        print("  [+] Successfully patched early install lock and log in libexviustest.js.so")
                    if v24_loader in body:
                        body = body.replace(v24_loader, v24_loader_fixed, 1)
                        print("  [+] Successfully patched robust loader hook with emulator fallback in libexviustest.js.so")
                    elif broken_loader in body:
                        body = body.replace(broken_loader, fixed_loader, 1)
                        print("  [+] Successfully patched linker64 loader hook in libexviustest.js.so")
                    old_header = b':p(e,"header",e.menu.selected.label+"  \\u25BC",B0(e)-V0(e)/2+16,W0(e),20,s0+6)}'
                    new_header = b':(p(e,"header",e.menu.selected.label+"  \\u25BC",B0(e)-V0(e)/2+16,W0(e),20,s0+6),(e.menu.selected.id==="custom"&&e.menu.custom_target_name?p(e,"custom_target",e.menu.custom_target_name,B0(e)-V0(e)/2-240,W0(e),16,s0+6):p(e,"custom_target","",0,0)))}'
                    if old_header in body:
                        body = body.replace(old_header, new_header, 1)
                        print("  [+] Successfully patched custom target focus indicator into libexviustest.js.so")
                    old_k0 = b'k0=e=>e.startsWith("header:")'
                    new_k0 = b'k0=e=>e==="gacha_limit"?"Please select a rate-up character through the Drop Rates button before summoning.":e.startsWith("header:")'
                    old_q0 = b'if(this.id=null,s>15&&s<96){let d=(r&1?e[1].add(16).readPointer():e[1].add(1)).readUtf8String(s);n0[d]?this.id="header:"+d:'
                    new_q0 = b'if(this.id=null,s>15&&s<96){let d=(r&1?e[1].add(16).readPointer():e[1].add(1)).readUtf8String(s);(d==="GACHA_STEP_UP_LIMIT_OVER"||d==="GACHA_LIMIT_OVER")?this.id="gacha_limit":n0[d]?this.id="header:"+d:'
                    if old_k0 in body and old_q0 in body:
                        body = body.replace(old_k0, new_k0, 1).replace(old_q0, new_q0, 1)
                        print("  [+] Successfully patched custom rate-up reminder dialog into libexviustest.js.so")
                    old_friends_blocked = b'new Set(["share_btn","facebook_btn","reinforcement_setting_btn"])'
                    new_friends_blocked = b'new Set(["share_btn","facebook_btn"])'
                    if old_friends_blocked in body:
                        body = body.replace(old_friends_blocked, new_friends_blocked, 1)
                        print("  [+] Successfully enabled Companion Settings button (reinforcement_setting_btn) in libexviustest.js.so")
                    old_title1 = b'let L=100,a0=101,b=new Set([106,107,109]),y=P=>{let V=Memory.alloc(24);return V.writeByteArray(new Array(24).fill(0)),V.writeU8(P.length*2),V.add(1).writeUtf8String(P),V},D={BTN_INFO:y("New Game"),BTN_RESTORE:y("Continue")},T=y(""),R=P=>{let V=P.readU8(),x=V&1?P.add(8).readU64().toNumber():V>>>1;return x>64?"":(V&1?P.add(16).readPointer():P.add(1)).readUtf8String(x)},t0=0;t.push(D,T,Interceptor.attach(z.setBtn,{onEnter(P){b.has(P[3].toInt32())&&(P[1]=ptr(0)),t0++},onLeave(){t0--}})),t.push(Interceptor.attach(z.getText,{onEnter(P){this.label=t0?D[R(P[1])]:void 0},onLeave(P){this.label&&P.replace(this.label)}})),t.push(Interceptor.attach(z.setImageBtn,{onEnter(P){P[4]=T}}));let c0=0;t.push(Interceptor.attach(z.touchEnded,{onEnter(){c0++},onLeave(){c0--}})),t.push(Interceptor.attach(z.isTouchButton,{onEnter(P){this.tag=c0?P[1].toInt32():0},onLeave(P){if(b.has(this.tag)){P.replace(ptr(0));return}if(!(this.tag!==L&&this.tag!==a0||!(P.toInt32()&1))){if(this.tag===a0)n("LOCAL_TITLE_CONTINUE");else try{s("titleAction","(Ljava/lang/String;)Ljava/lang/String;",["new"]),n("LOCAL_TITLE_NEW_GAME")}catch(V){n("LOCAL_TITLE_NEW_GAME_ERROR "+V);return}P.replace(ptr(0))}}}));'
                    new_title1 = b'let L=100,a0=101,b=new Set([100,106,107,109]),y=P=>{let V=Memory.alloc(24);return V.writeByteArray(new Array(24).fill(0)),V.writeU8(P.length*2),V.add(1).writeUtf8String(P),V},D={BTN_INFO:y(""),BTN_RESTORE:y("System")},T=y(""),R=P=>{let V=P.readU8(),x=V&1?P.add(8).readU64().toNumber():V>>>1;return x>64?"":(V&1?P.add(16).readPointer():P.add(1)).readUtf8String(x)},t0=0;t.push(D,T,Interceptor.attach(z.setBtn,{onEnter(P){b.has(P[3].toInt32())&&(P[1]=ptr(0)),t0++},onLeave(){t0--}})),t.push(Interceptor.attach(z.getText,{onEnter(P){this.label=t0?D[R(P[1])]:void 0},onLeave(P){this.label&&P.replace(this.label)}})),t.push(Interceptor.attach(z.setImageBtn,{onEnter(P){P[4]=T}}));let c0=0,dm=false,ts=null;t.push(Interceptor.attach(z.touchEnded,{onEnter(P){c0++;ts=P[0];dm=false;},onLeave(){c0--;if(dm&&ts){try{ts.add(0x5e4).writeU32(8)}catch(e){}}}})),t.push(Interceptor.attach(z.isTouchButton,{onEnter(P){this.tag=c0?P[1].toInt32():0},onLeave(P){if(b.has(this.tag)){P.replace(ptr(0));return}if(this.tag===a0&&(P.toInt32()&1)){dm=true;try{s("titleAction","(Ljava/lang/String;)Ljava/lang/String;",["data_management"]);n("LOCAL_TITLE_DATA_MANAGEMENT")}catch(V){n("LOCAL_TITLE_DM_ERROR "+V)}P.replace(ptr(0))}}}));'
                    old_title2 = b'let b=100,O=101,H=new Set([106,107,109]),v=E=>{let L=Memory.alloc(24);return L.writeByteArray(new Array(24).fill(0)),L.writeU8(E.length*2),L.add(1).writeUtf8String(E),L},G={BTN_INFO:v("New Game"),BTN_RESTORE:v("Continue")},V=v(""),R=E=>{let L=E.readU8(),M=L&1?E.add(8).readU64().toNumber():L>>>1;return M>64?"":(L&1?E.add(16).readPointer():E.add(1)).readUtf8String(M)},r0=0;o.push(G,V,Interceptor.attach(Y.setBtn,{onEnter(E){H.has(E[3].toInt32())&&(E[1]=ptr(0)),r0++},onLeave(){r0--}})),o.push(Interceptor.attach(Y.getText,{onEnter(E){this.label=r0?G[R(E[1])]:void 0},onLeave(E){this.label&&E.replace(this.label)}})),o.push(Interceptor.attach(Y.setImageBtn,{onEnter(E){E[4]=V}}));let g0=0;o.push(Interceptor.attach(Y.touchEnded,{onEnter(){g0++},onLeave(){g0--}})),o.push(Interceptor.attach(Y.isTouchButton,{onEnter(E){this.tag=g0?E[1].toInt32():0},onLeave(E){if(H.has(this.tag)){E.replace(ptr(0));return}if(!(this.tag!==b&&this.tag!==O||!(E.toInt32()&1))){if(this.tag===O)n("LOCAL_TITLE_CONTINUE");else try{l("titleAction","(Ljava/lang/String;)Ljava/lang/String;",["new"]),n("LOCAL_TITLE_NEW_GAME")}catch(L){n("LOCAL_TITLE_NEW_GAME_ERROR "+L);return}E.replace(ptr(0))}}}));'
                    new_title2 = b'let b=100,O=101,H=new Set([100,106,107,109]),v=E=>{let L=Memory.alloc(24);return L.writeByteArray(new Array(24).fill(0)),L.writeU8(E.length*2),L.add(1).writeUtf8String(E),L},G={BTN_INFO:v(""),BTN_RESTORE:v("System")},V=v(""),R=E=>{let L=E.readU8(),M=L&1?E.add(8).readU64().toNumber():L>>>1;return M>64?"":(L&1?E.add(16).readPointer():E.add(1)).readUtf8String(M)},r0=0;o.push(G,V,Interceptor.attach(Y.setBtn,{onEnter(E){H.has(E[3].toInt32())&&(E[1]=ptr(0)),r0++},onLeave(){r0--}})),o.push(Interceptor.attach(Y.getText,{onEnter(E){this.label=r0?G[R(E[1])]:void 0},onLeave(E){this.label&&E.replace(this.label)}})),o.push(Interceptor.attach(Y.setImageBtn,{onEnter(E){E[4]=V}}));let g0=0,dm=false,ts=null;o.push(Interceptor.attach(Y.touchEnded,{onEnter(E){g0++;ts=E[0];dm=false;},onLeave(){g0--;if(dm&&ts){try{ts.add(0x5e4).writeU32(8)}catch(e){}}}})),o.push(Interceptor.attach(Y.isTouchButton,{onEnter(E){this.tag=g0?E[1].toInt32():0},onLeave(E){if(H.has(this.tag)){E.replace(ptr(0));return}if(this.tag===O&&(E.toInt32()&1)){dm=true;try{l("titleAction","(Ljava/lang/String;)Ljava/lang/String;",["data_management"]);n("LOCAL_TITLE_DATA_MANAGEMENT")}catch(L){n("LOCAL_TITLE_DM_ERROR "+L)}E.replace(ptr(0))}}}));'
                    if old_title1 in body:
                        body = body.replace(old_title1, new_title1, 1)
                        print("  [+] Successfully replaced title menu with Data Management dialog in libexviustest.js.so")
                    elif old_title2 in body:
                        body = body.replace(old_title2, new_title2, 1)
                        print("  [+] Successfully replaced title menu with Data Management dialog in libexviustest.js.so")
                    if modern_home:
                        carousel_pattern = rb'([a-zA-Z0-9_]+\("Home carousel",\(\)=>\{[a-zA-Z0-9_]+=)[a-zA-Z0-9_]+\([^)]*\)(\}\))'
                        body, c_count = re.subn(carousel_pattern, rb'\1null\2', body, count=1)
                        if c_count > 0:
                            print("  [+] Successfully disabled legacy carousel injection to enable Modern Home Layout")
                    data = b"\xf0\x9f\x93\xa6\n" + f"{len(body)} /source/exvius/android_test.js\n".encode("ascii") + sep + body
                elif info.filename == "assets/chaquopy/app.imy":
                    data = new_app_imy
                elif info.filename == "assets/chaquopy/build.json":
                    data = new_build_json
                elif info.filename == "classes4.dex":
                    data = new_classes4_dex
                    print(f"  [+] Injected updated classes4.dex ({len(data)} bytes)")
                elif info.filename == "classes7.dex":
                    data = new_classes7_dex
                    print(f"  [+] Injected updated classes7.dex ({len(data)} bytes)")
                elif info.filename == "AndroidManifest.xml":
                    m_bytes = bytearray(data)
                    for code in (9064, 9024, 9025):
                        old_vc = code.to_bytes(4, 'little')
                        if old_vc in m_bytes:
                            idx = m_bytes.find(old_vc)
                            m_bytes[idx:idx+4] = (9999).to_bytes(4, 'little')
                            print(f"  [+] Successfully bumped versionCode from {code} to 9999 in AndroidManifest.xml")
                            break
                    data = bytes(m_bytes)
                if info.filename.startswith("lib/") and info.filename.endswith(".so"):
                    compress_type = zipfile.ZIP_STORED
                new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new_info.compress_type = compress_type
                new_info.external_attr = info.external_attr
                zout.writestr(new_info, data)

    # Zipalign
    subprocess.run([ZIPALIGN, "-p", "-f", "4", unaligned, out_apk_path], check=True)
    if os.path.exists(unaligned):
        os.remove(unaligned)

    # Sign with local-signing.keystore
    subprocess.run([
        APKSIGNER, "sign",
        "--ks", KEYSTORE,
        "--ks-key-alias", "androiddebugkey",
        "--ks-pass", "pass:android",
        "--key-pass", "pass:android",
        out_apk_path
    ], check=True)
    
    # Verify
    subprocess.run([APKSIGNER, "verify", out_apk_path], check=True)
    print(f"[✓] Successfully built and signed: {out_apk_path}")

if __name__ == "__main__":
    target = sys.argv[1].lower() if len(sys.argv) > 1 else "all"

    # Targets map to: (out_apk_path, include_bonus, branch, modern_home)
    build_targets = {
        "forever":          ("release/FFBE-Forever.apk", False, "main", False),
        "standard-classic": ("release/exvius-offline-v0.1.24-standard-classic.apk", False, "main", False),
        "standard-modern":  ("release/exvius-offline-v0.1.24-standard-modern.apk", False, "main", True),
        "bonus-classic":    ("release/exvius-offline-v0.1.24-bonus-classic.apk", True, "main", False),
        "bonus-modern":     ("release/exvius-offline-v0.1.24-bonus-modern.apk", True, "main", True),
        "experimental":     ("release/exvius-offline-v0.1.24-experimental.apk", True, "experimental", True),
    }

    to_build = []
    if target == "all":
        to_build = list(build_targets.keys())
    elif target in ("modern", "both-modern"):
        to_build = ["standard-modern", "bonus-modern"]
    elif target in ("classic", "both-classic"):
        to_build = ["standard-classic", "bonus-classic"]
    elif target in build_targets:
        to_build = [target]
    else:
        print(f"Unknown target '{target}'. Available: all, modern, classic, standard-classic, standard-modern, bonus-classic, bonus-modern, experimental")
        sys.exit(1)

    for key in to_build:
        out_path, bonus, branch, modern = build_targets[key]
        patch_apk(out_path, include_bonus=bonus, branch=branch, modern_home=modern)

    # Maintain backward compatibility aliases if corresponding modern builds were made
    if os.path.exists("release/exvius-offline-v0.1.24-bonus-modern.apk"):
        shutil.copyfile("release/exvius-offline-v0.1.24-bonus-modern.apk", "release/exvius-offline-v0.1.24-patched-bonus.apk")
        shutil.copyfile("release/exvius-offline-v0.1.24-bonus-modern.apk", "release/latest-bonus.apk")
    if os.path.exists("release/exvius-offline-v0.1.24-standard-modern.apk"):
        shutil.copyfile("release/exvius-offline-v0.1.24-standard-modern.apk", "release/exvius-offline-v0.1.24-patched.apk")
