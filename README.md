# Fuck 某u远程

NearScreen 是一款用 Android 手机远程控制 Windows 电脑的远程桌面应用。手机扫描电脑上的二维码，电脑确认授权后即可查看桌面、使用键盘鼠标或临时协助访客。同一局域网支持 UDP 直连，跨网通过 WebRTC 尝试 P2P 连接。

## 运行与升级

从[发布页](https://github.com/Jushann/NearScreen/releases/latest)下载 Windows x64 压缩包和 Android APK。当前配套版本为 Windows 1.4.36 和 Android 1.4.35。已有 Android 1.4.35 的用户只需更新电脑端。

先从系统托盘退出旧版电脑端，再将 ZIP 中的 `NearScreen.exe` 解压到原安装目录并启动。使用桌面快捷方式时，请确认它指向刚解压的文件。配置和可信设备记录保存在当前用户的 `LocalAppData/NearScreen` 目录。

## Windows 1.4.36 更新

- 首页集中显示扫码配对、共享状态与六项实时指标。USB 会话也能查看发送帧率和码率，无法取得的指标显示 `N/A`。
- 在「设置 → 外观」切换 Liquid Glass 或 Classic。新版支持日间、夜间和跟随系统，提供自动、极致、均衡、流畅、关闭五档玻璃渲染质量。
- 更新分段选择器、开关、下拉菜单、按钮和输入框。改进设置页滚动时的裁剪和刷新，修复切换界面后遗留的滚轮回调。

## 扫码

电脑首页自动生成有效期 120 秒的二维码。手机点“扫码连接电脑”，允许本次使用摄像头。两端核对六位数字，电脑端勾选“已核对手机上的六位数字”后才能允许。信任此设备是独立选项，默认关闭。二维码被使用、拒绝、替换或过期后，需要重新生成。扫描时请保持两端时钟同步。局域网使用 TCP/UDP 43729，Windows 防火墙需在对应网络允许此 EXE；跨网信令使用配置的 WSS 服务。默认公共 MQTT 的主题标识、连接时间可能对服务可见，SDP 请求和答复传输前经过端到端加密。

## 访客协助

手机底部选择「访客协助」再扫码。电脑每次都需明确允许，本次会话仅使用临时身份，双方都不新增可信设备记录。

## 手动连接

电脑“设置 → 高级连接 · 手动 SDP 配对”。手机生成完整邀请，电脑本地允许并生成答复，再粘回同一台手机。旧控制端可使用此流程。可信重连继续使用原有在 WebRTC 数据通道内颁发的设备凭据；每次请求经过 AES-GCM 验证并检查持久化递增序号。更改 MQTT 地址后，需对仍然保存旧服务地址的手机重新配对。

## 控制与画质

首页“停止共享”结束当次会话；托盘“暂停远程控制”会拒绝新请求。安全页可随时禁止鼠标或键盘。网络策略变更会结束当前会话，下一次连接按新策略检查实际 ICE 路径。设备页撤销信任后立即删除相应持久凭据，同时结束该设备的活动会话。屏幕查看是获准会话的基础权限。本版本支持鼠标、限定按键和屏幕画面。

画质档位按宽高比缩放到相应边界，原画保留选中显示器的分辨率。支持手机指定 30—240 的整数目标帧率。首次使用新版手机的默认设置由电脑端决定，手机明确选择后可调整当前会话；Windows 最高帧率始终生效。Windows 端主动改画质或帧率也会立即调整当前会话。高分辨率、高帧率组合属于实验性目标。Windows 优先使用 DXGI 桌面复制，无法访问指定输出时回退到 MSS/GDI。连接性能显示当前采集后端。实际帧率受采集、软件编码、带宽、接收端解码和刷新率影响。全屏时画面保持比例，留白为纯黑。

## 网络与存储

STUN 与可选的 TURN 在设置页配置。TURN 用户和密码保存在本机加密配置内，不随二维码发送；电脑端使用配置的中继服务收集候选地址。界面仅在实际选中 relay 候选时显示 TURN。局域网通过实际 ICE 两端与本机接口网段判定。VPN 接口可形成虚拟局域网。默认没有配置 TURN。MQTT URL 使用 wss://主机:端口/路径。日志可以自定义目录。操作系统登录自启通过当前用户的 Windows Run 项实现，默认关闭。

## 构建 Windows

使用 Windows x64、Python 3.12、带 Tcl/Tk 的解释器。进入 windows 目录，安装 requirements.txt，执行 ./build.ps1 -Python <解释器路径> -OutputDirectory <输出目录>。脚本使用 PyInstaller 生成独立 EXE，也可执行 python host.py。配置数据与可执行程序目录独立。

## 构建 Android

设置 JAVA_HOME（JDK 17）与 ANDROID_HOME，安装 Android Platform 35 和 Build Tools 35.0.0，PowerShell 执行 ./android/build.ps1 -KeyStore <自有签名库路径> -Alias <密钥别名>。支持用环境变量 NEARSCREEN_KEYSTORE_PASSWORD 提供口令，或交互输入。自编译版本需要同一签名才能覆盖已有 APK。最低 Android 8，依赖支持 WebRTC 和 Web Crypto 的系统 WebView。ZXing core 与 jsQR 随包离线解码，两者许可随源码提供。

## 自动测试

python -m unittest discover -s windows/tests -p "test_*.py" -v
Windows 桌面端到端测试脚本为 windows/tests/integration_ui.py，需要可见桌面、Microsoft Edge，以及 playwright 和 zxing-cpp。运行时保持测试窗口可见；脚本从窗口读取实际二维码，验证授权、拒绝、视频、设备重连及撤销。测试使用独立临时信任库及端口 43730。

在 Windows 可见桌面运行 `python windows/tests/integration_scroll.py`，可检查滚轮和滚动条、窗口缩放、日夜主题、控件交互与 Classic 切换。可在命令末尾指定截图输出目录。
