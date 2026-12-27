# 多线程下载器 · 安卓 App（WebView 壳）

`com.mtdl.app` —— 把电脑端 `MTDownloader.exe` 提供的手机版网页 `/m` 装进一个原生 WebView 壳里：

- 默认服务器地址 `http://192.168.1.100:8765`（首页右上角 ⚙ 可改；连不上时出现的「连不上电脑端服务」错误页里也能直接填地址重连，地址存在 SharedPreferences `mtdl/server`）。
- 播放视频支持原生全屏（`WebChromeClient.onShowCustomView/onHideCustomView`），页面默认跟随系统旋转/缩放；播放器里「旋转」按钮强制横屏，再按一次恢复跟随系统。
- 返回键先关网页里的弹层（播放器 / 候选 / 投屏面板 / 对话框 / 上级目录），再走 WebView 历史，最后退出。
- 支持双指缩放、JS 桥 `MtdlApp`（`isApp/openSettings/rotate/toast/getClipboard/getServerUrl`）。
- 依赖：Android 8.0+（minSdk 26），无需 Google Play 服务。

## 目录

```
android/
  settings.gradle / build.gradle / gradle.properties
  app/build.gradle
  app/src/main/AndroidManifest.xml
  app/src/main/java/com/mtdl/app/MainActivity.java
  app/src/main/res/values/{strings,colors,styles}.xml
  app/src/main/res/mipmap-xxxhdpi/ic_launcher.png   # 二进制图标，本地补齐，未随仓库上传
```

> 以下为**本地私有**文件，已在 `.gitignore` 排除、不随仓库分发：`local.properties`（SDK 路径）、`keystore.properties`（签名配置）、`build_tools/mtdl-release.keystore`（签名库）。`keystore.properties` 指向该 keystore（alias `mtdl`）；clone 后按本机环境自行创建，缺失时构建不配置签名。`ic_launcher.png` 为二进制图标，需自行补齐（建议 192×192 px）。

## 构建（离线可用）

需要 Android SDK（platforms;android-36、build-tools）、JDK 21、Gradle 9.3.1（缓存 AGP 9.1.0）：

```powershell
cd android
$env:JAVA_HOME='<JDK21 路径>'
$env:ANDROID_HOME='<Android SDK 路径>'
$env:ANDROID_SDK_ROOT='<Android SDK 路径>'
$env:GRADLE_USER_HOME='<用户目录>\.gradle'
& '<Gradle 安装目录>\bin\gradle.bat' --offline --no-daemon assembleRelease
```

产物：`app\build\outputs\apk\release\app-release.apk`，然后复制到 `dist\MTDownloader-2.7.10.apk`。

> 第一次尝试用 Gradle 8.13 + 旧 Gradle 缓存（AGP 8.10.1）离线构建会缺 `kotlin-reflect:2.1.0`
> 等依赖；改用本机已有的 AGP 9.1.0 + Gradle 9.3.1 缓存（`<用户目录>\.gradle`）即可离线成功。

## 安装与使用

1. 电脑上运行 `dist\MTDownloader.exe`（默认 0.0.0.0:8765，需放行 Windows 防火墙 8765 端口，例如点工作台右栏「扫码打不开？放行防火墙」）。
2. 手机与电脑连同一个 Wi-Fi；`adb install -r dist\MTDownloader-2.7.10.apk` 或直接拷贝 APK 安装。
3. 打开 App；若电脑 IP 不是 `192.168.1.100`，点右上角 ⚙ 填写 `http://<电脑IP>:8765` 后「连接」。

## 修改后重新验证

```powershell
adb install -r app\build\outputs\apk\release\app-release.apk
adb shell am start -n com.mtdl.app/.MainActivity
adb shell "cat /proc/net/unix | grep webview_devtools_remote"   # 取 pid
adb forward tcp:9333 localabstract:webview_devtools_remote_<pid>
# 用 WebView DevTools（http://127.0.0.1:9333/json）做 CDP 检查
```

已知注意点：

- 修改 `app/web/mobile.*` 后要**重新打包 EXE**（web 文件打在 EXE 里）并重启 EXE，手机端刷新后才生效。
- 构建 APK 时若未设置 `JAVA_HOME`，Gradle 会用错误的 JDK；离线缓存目录用 `<用户目录>\.gradle`。
- 屏幕旋转设置：`adb shell settings put system accelerometer_rotation 1` 恢复自动旋转；测试时可临时设为 0 + `user_rotation 1` 强制横屏。
