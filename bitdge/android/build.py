# -*- coding: utf-8 -*-
"""
BitEdge 安卓 APK 构建脚本（无 Gradle，跨平台）：
  aapt2 compile/link -> javac -> d8 -> zipalign -> apksigner

依赖（环境变量或默认 toolchain 路径）：
  BITDGE_JDK      JDK 17 根目录（含 bin/java）
  BITDGE_SDK      Android SDK 根目录（含 build-tools/ platforms/ platform-tools/）

用法：
  python build.py            # 构建 app/build/bitdge-v1.0.0.apk（自动建 debug keystore）
  python build.py install    # 构建 + adb install 到连接的设备/模拟器
  python build.py clean
"""

import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))            # android/
APP = os.path.join(HERE, "app")
TC = os.path.join(HERE, "toolchain")
OUT = os.path.join(APP, "build")

VERSION = "1.0.0"

JDK = os.environ.get("BITDGE_JDK") or os.path.join(TC, "jdk17", "jdk-17.0.21.1+2")
SDK = os.environ.get("BITDGE_SDK") or os.path.join(TC, "sdk")
BUILD_TOOLS = os.path.join(SDK, "build-tools", "34.0.0")
ANDROID_JAR = os.path.join(SDK, "platforms", "android-34", "android.jar")
KEYSTORE = os.path.join(HERE, "bitdge.keystore")

IS_WIN = os.name == "nt"


def tool(name):
    exe = os.path.join(BUILD_TOOLS, name + (".exe" if IS_WIN else ""))
    if os.path.exists(exe):
        return exe
    return os.path.join(BUILD_TOOLS, name + (".bat" if IS_WIN else ""))


def run(cmd, **kw):
    print("+", " ".join(cmd) if isinstance(cmd, list) else cmd)
    env = dict(os.environ)
    env["PATH"] = os.path.join(JDK, "bin") + os.pathsep + env.get("PATH", "")
    if IS_WIN and cmd[0].endswith(".bat"):
        cmd = ["cmd", "/c"] + list(cmd)
    r = subprocess.run(cmd, env=env, **kw)
    if r.returncode != 0:
        raise SystemExit(f"FAILED ({r.returncode}): {cmd}")


def collect_java(root):
    out = []
    for dp, _, fns in os.walk(root):
        for fn in fns:
            if fn.endswith(".java"):
                out.append(os.path.join(dp, fn))
    return sorted(out)


def build():
    if not os.path.isdir(SDK) or not os.path.exists(ANDROID_JAR):
        raise SystemExit(f"Android SDK 未就绪：{SDK}\n先跑 sdkmanager 装 platform-tools / platforms;android-34 / build-tools;34.0.0")

    gen = os.path.join(APP, "gen")
    obj = os.path.join(APP, "obj")
    dex = os.path.join(APP, "dex")
    for d in (gen, obj, dex):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)

    res = os.path.join(APP, "res")
    manifest = os.path.join(APP, "AndroidManifest.xml")
    compiled = os.path.join(obj, "res.zip")
    unsigned = os.path.join(obj, "unsigned.apk")
    aligned = os.path.join(obj, "aligned.apk")
    final = os.path.join(OUT, f"bitdge-v{VERSION}.apk")

    # 1. aapt2 compile + link（同时生成 R.java）
    run([tool("aapt2"), "compile", "--dir", res, "-o", compiled])
    run([tool("aapt2"), "link",
         "-o", unsigned,
         "-I", ANDROID_JAR,
         "--manifest", manifest,
         "--java", gen,
         "--min-sdk-version", "26",
         "--target-sdk-version", "34",
         "--version-code", "1",
         "--version-name", VERSION,
         compiled])

    # 2. javac
    srcs = collect_java(os.path.join(APP, "src")) + collect_java(gen)
    cp = ANDROID_JAR
    run([os.path.join(JDK, "bin", "javac" + (".exe" if IS_WIN else "")),
         "-encoding", "utf-8", "-source", "11", "-target", "11",
         "-classpath", cp, "-d", obj] + srcs)

    # 3. d8 -> classes.dex
    classes = []
    for dp, _, fns in os.walk(obj):
        for fn in fns:
            if fn.endswith(".class"):
                classes.append(os.path.join(dp, fn))
    run([tool("d8"), "--min-api", "26", "--lib", ANDROID_JAR, "--output", dex] + classes)

    # 4. dex 打入 APK（STORED，对齐友好）
    with_apk = os.path.join(obj, "with-dex.apk")
    with zipfile.ZipFile(unsigned) as zin, \
         zipfile.ZipFile(with_apk, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.external_attr = item.external_attr
            zi.compress_type = zipfile.ZIP_STORED if item.filename.endswith(".dex") else zipfile.ZIP_DEFLATED
            zout.writestr(zi, data)
        zout.write(os.path.join(dex, "classes.dex"), "classes.dex",
                   compress_type=zipfile.ZIP_STORED)

    # 5. zipalign
    run([tool("zipalign"), "-f", "-p", "4", with_apk, aligned])

    # 6. 签名（debug keystore，自动建）
    if not os.path.exists(KEYSTORE):
        run([os.path.join(JDK, "bin", "keytool" + (".exe" if IS_WIN else "")),
             "-genkeypair", "-v", "-keystore", KEYSTORE,
             "-alias", "bitdge", "-keyalg", "RSA", "-keysize", "2048",
             "-validity", "10000",
             "-storepass", "bitdge123", "-keypass", "bitdge123",
             "-dname", "CN=BitEdge, OU=Dev, O=bitdge.com"])
    if os.path.exists(final):
        os.remove(final)
    run([tool("apksigner"), "sign",
         "--ks", KEYSTORE, "--ks-pass", "pass:bitdge123",
         "--out", final, aligned])

    size = os.path.getsize(final)
    print(f"\nOK -> {final} ({size/1024:.0f} KB)")


def install():
    build()
    apk = os.path.join(OUT, f"bitdge-v{VERSION}.apk")
    adb = os.path.join(SDK, "platform-tools", "adb" + (".exe" if IS_WIN else ""))
    run([adb, "install", "-r", apk])


if __name__ == "__main__":
    if "clean" in sys.argv:
        shutil.rmtree(os.path.join(APP, "build"), ignore_errors=True)
        for d in ("gen", "obj", "dex"):
            shutil.rmtree(os.path.join(APP, d), ignore_errors=True)
        print("cleaned")
    elif "install" in sys.argv:
        install()
    else:
        build()
