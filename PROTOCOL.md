# NearScreen 1.6.0 连接与扩展协议

Android 1.6.5 与 Windows 1.6.0 沿用相同协议。Android 的自动重连开关仅保存在本机，默认开启。关闭后不再自动发起可信连接，取消等待或协商中的自动重试，保留已建立的会话和手动连接入口。USB 优先选项、会话心跳与主机授权策略独立生效。

本说明适用于 Windows 共享端和 Android 控制端。传输角色统一为 host 与 controller。通信不需要交换操作系统类型、驱动句柄、平台文件路径、文件 URI 或剪贴板对象。版本分开演进。配对与可信信令仍为 v1，媒体遵循 SDP / RTP，应用会话扩展为 v2。

1.6.0 兼容旧会话，第 8 节补充 HDR、语音与本地隐私控制，第 9 节列出本版验证结果。旧版测试记录保留在第 7 节。

## 1. 建立授权会话

1. 主机生成一次性二维码，格式为 `nearscreen:1:` 后接紧凑 UTF-8 JSON。字段 i 是 16 随机字节的小写十六进制，k 是临时 P-256 未压缩公钥的标准 Base64，e 是过期 Unix 秒，h 是本地候选地址数组，m 与 s 分别是 WSS MQTT 和 STUN 地址，guest 标记访客能力。有效期 120 秒。重生成、授权完成或过期后旧会话作废。
2. 控制端生成临时 P-256 ECDH 密钥。共享秘密经 HKDF-SHA256 得到 32 字节密钥，salt 为 UTF-8 的 i，info 为 `NearScreen QR v1`。双方显示 SHA-256(key || ASCII("compare")) 前 4 字节大端无符号数模 1000000，补零为六位。
3. 控制端对原始 UTF-8 字节 `{id,guest,name,offer}` 做 ECDSA P-256/SHA-256 签名。签名为 32 字节大端 r 和 s 串联。明文 `{signed,identity,signature}` 三项均为标准 Base64，分别封装原字节、身份公钥和签名。短期访客使用一次性身份。外层 `{qr:1,id,pub,body}` 携带会话号、Base64 临时公钥及加密负载。以下 body 均为 Base64(12 字节随机 IV || AES-256-GCM 密文 || 16 字节 tag)，每条消息使用新 IV。此处 AAD 是 `QR1/{id}/in`，答复是 `QR1/{id}/out`，答复外层为 `{id,body}`，解密得到 answer 或 error。
4. 主机校验身份签名、会话及 SDP 指纹，用户核对数字并同意。只有用户勾选信任，才在加密数据通道中下发 `trusted`，含 id、随机 key、hostId、name、hosts、cloud、mqtt 和 stun。访客不保存凭据也不自动重连。手动 SDP 需从可信途径交换原始邀请与答复，手工确认授权。媒体使用 DTLS-SRTP，可靠数据通道使用 SCTP/DTLS。
5. 本地信令按行传输 JSON，TCP 43729。可信重连可先向 UDP 43729 广播 ASCII `NS1` 加 32 位设备 ID，响应只提供发现线索。云信令使用 MQTT over WSS，主题 `nearscreen/1/{id}/in` 与 `/out`，QoS 1，禁止 retained。信令服务可以看到主题和时序。单条信令按 64 KiB 上限设计。
6. 可信重连发送 `{id,body}`，明文 `{seq,time,offer}`，AAD 为 `{id}/in`。seq 是持久化单调递增整数，time 是 Unix 秒，允许偏差 180 秒。主机拒绝过期、重复、未知或已撤销凭据，先保存序号再处理邀请。答复的 AAD 为 `{id}/out`，明文 `{seq,answer}`，控制端校验 ID 与序号。沿用 v1 的错误答复 `{error:字符串}`，鉴权失败的包可直接丢弃。每次重建连接重新检查网络路径、全局及设备授权。

## 2. 版本、媒体和握手

控制端生成含 recvonly 视频的 WebRTC Offer，在原 JSON 中增加可选 ns。下面是结构示例，数值供说明字段使用。

```json
{
  "type": "offer", "sdp": "…", "stun": true,
  "ns": {
    "v": 2, "codec": "auto", "resume": false,
    "decode": {
      "hevc": {"hardware": true, "profile": "main", "depth": 8,
               "modes": [[1280,720,60],[2560,1440,60]], "decoder": "…"}
    }
  }
}
```

- codec 可选 auto、h264、hevc、av1。decode 按格式列能力。modes 中每个元素为宽、高、该组合的最高申请 fps，方向独立。depth 为位深，当前只发送 8 位。decoder 是可选的本地实现名称，只作诊断。无可验证硬解能力时不填该格式。客户端的格式和 Windows 设置冲突时，明确选择优先，auto 沿用电脑偏好。电脑最高帧率与解码能力共同限幅。
- 只有 SDP 提供对应 payload type 且双方能力足够时才能选用。先试指定格式，再依次尝试 HEVC Main、AV1 Profile 0、H.264 Baseline 分包模式 1、旧版 VP8。编码端按实际尺寸及帧率尝试打开并输出关键帧，探测结果按配置缓存。硬件后端按 NVENC、AMF、QSV、硬件 MF 顺序探测。编码器初始化成功不代表持续吞吐量。
- RTP 视频时钟为 90 kHz。H.264 用 Annex B 拆 NAL 和 FU-A。HEVC 用 [RFC 7798](https://www.rfc-editor.org/rfc/rfc7798.html) 单 NAL 或 type 49 FU，SRST 无 DON。AV1 按 [AV1 RTP](https://aomediacodec.github.io/av1-rtp-spec/) 发送 W=1 的 OBU 或其分片，按 Z/Y/N 标明延续与新序列。格式改变时使用 Answer 中已协商的 PT，重新生成关键帧，不复用旧格式的 RTX 关联。旧邀约不追加格式也不改变原有编码器路径。
- 应用通道标签 `control`，可靠、有序。只在已授权连接 open 之后发送原有 hello 与 v2 hello。每个扩展事件为单个 UTF-8 JSON 文本，外层固定 `{"type":"ns","v":2,"op":"…"}`，下表字段平铺。不得依靠扩展 hello 替代认证。未收到 v2 hello 时正常使用 v1 控制事件。控制端等待 4.5 秒后显示兼容提示。不识别的可选字段忽略，缺少能力时不启用对应功能。

| op | 方向 | 附加字段与处理 |
|---|---|---|
| hello | 控制端 → 主机 | features 字符串数组，支持 display、codec、resume、clipboard、file，1.6.0 新增 hdr、mic、privacy，详见第 8 节。每个新通道只握手一次 |
| hello | 主机 → 控制端 | features 交集、encoder、displays、selected、clipboard、files。最后两项为本机方向权限与文件许可，不等于用户批准接收某份文件 |
| codec | 控制端 → 主机 | codec 枚举，重试对应后端，清除失败记录 |
| video | 主机 → 控制端 | encoder 后端名，codec，hardware 布尔值，profile 或 null，depth，dimensions 宽×高，decoderLimit 或 null，reason 说明 |
| decoder | 控制端 → 主机 | name 显示实际可得的解码器信息。若 WebView 未公开名称，标注 N/A 和候选，不能把候选当作实测 |
| keyframe / videoError | 控制端 → 主机 | 请求刷新，或携带 codec 关闭当前失败格式并尝试下一格式 |
| display | 双向 | 请求 id。答复或热插拔通知包含 displays 与 selected。不存在时发 DISPLAY_GONE，连续切换过快返回 BUSY |
| ping / pong | 请求 / 回应 | 前台约 2.4 秒一次。控制端 14 秒无响应触发恢复，主机 5 秒无心跳释放持续输入，18 秒结束失联会话 |
| release / end | 控制端 → 主机 | 释放按住的鼠标和触点，或主动结束会话。组合键在主机端成对按下并释放 |
| end | 主机 → 控制端 | reason 为 stopped 或 revoked，停止重试。旧版 revoked 仍可删除对应凭据 |
| error | 主机 → 控制端 | code 为 VERSION、UNSUPPORTED、DISPLAY_GONE 或 BUSY，message 是界面说明。未授权或无效消息可以丢弃 |

显示器数据为 `{id,name,primary,virtual,left,top,width,height,hz,scale}`。id 是不透明字符串。位置和尺寸均为物理像素，有符号坐标允许负值。hz 是系统报告的整数刷新率，scale 为缩放百分数或 null。指针和触点映射为 origin + round(normalized × (size − 1))，不再乘 DPI。切换时释放原输入，丢弃旧采集帧，申请关键帧，等新目标视频开始发送后再允许定位。会话选择不覆盖默认屏幕。未枚举到的屏幕不能作为目标。

连接状态为 idle、connecting、connected、offline、retrying、failed、stopped。先给原 ICE 连接 5 秒恢复机会。可信设备再依次延迟 1、2、4、8、16、16 秒发起认证，耗时不包含信令与 ICE 超时。网络恢复或前台恢复可提前唤醒。不可见时延后新的重试。取消、主动退出、主机明确终止、授权拒绝不继续。凭据失效而对端静默时最终到达上限。重连仅保留本次进程内的会话状态。若网络允许，先 LAN 后 P2P。

## 3. 纯文本剪贴板

- policy 请求携带 clipboard，取值 off、both、send、receive，方向以配置所在端为准。主机回复 policy 的 clipboard 为主机策略，send、receive 是以控制端为准的交集布尔值，files 是当前文件许可。两端默认关闭。临时设备需在主机当前会话显式启用。无授权的 USB、旧版会话不使用此消息。
- clip 双向发送 `{id,source,mime,size,text}`。id 为 12 随机字节的 24 位十六进制字符串，source 为 host 或 controller，mime 固定 text/plain，size 是 UTF-8 字节数。限 1 至 8192 字节，不允许 NUL。保存原换行，不转换到 HTML。双方用内容和最近 64 个 ID 去重，限制写入频率，主机约每秒检查一次序号，手机在前台操作，允许手动发送。启用时不主动读取旧文本。请勿复制敏感信息，平台标志无法识别所有密码或验证码。
- clipAck 格式 `{id,status}`。状态为 OK、DENIED、BUSY、INVALID、DUPLICATE。拒绝、后台或系统繁忙时不自动重放剪贴板内容。日志不写入正文。

## 4. 文件传输

控制端另建同一 PeerConnection 上的 `file-v2` 可靠有序通道。每条文本消息带 `v:2`、op、id，出错回应只带 v、op、code。id 为 16 随机字节的 32 位小写十六进制字符串。每通道串行传输，一个活动任务，一个在途块。二进制消息只包含当前任务该偏移的原始字节，长度 1–32768。偏移与长度都是字节整数。每批最多 16 个，单个最多 8 GiB，文件名限 180 字符且不可包含目录、设备名或流标识。

| op | 方向 | 字段与含义 |
|---|---|---|
| offer | 控制端 → 主机 | name、size。手机上传，电脑用户必须选定新的保存位置 |
| pick / list | 请求 / 回复 | 主机本地多选文件。items 为 `[{id,name,size}]`，每项独立任务 ID，控制端确认后接收 |
| resume / ready | 请求 / 回复 | 请求携带 name、size。已存在的任务必须归属同一授权身份。ready 返回 upload、offset、done。初次 offer 也用 ready 回复 |
| 二进制 / ack | 上传 / 回复 | 共享端写入临时文件并增量计算 SHA-256 后回复 offset。断线丢失的最后一个确认以 ready 为准 |
| next / 二进制 | 下载请求 / 回复 | next.offset 为下一个需要的偏移，同时确认上一块。重发相同偏移时重送尚未确认的块，不重复计入哈希 |
| digest | 主机 → 控制端 | 下载达到 size 后，主机发送 sha256，小写 64 位十六进制 |
| finish / done | 请求 / 回复 | 双方交换 sha256 并校验长度。上传校验通过后在同目录改名，不覆盖现有文件。下载校验成功后仍需用户选择本地保存位置 |
| cancel / cancelled | 请求 / 回复 | 丢弃对应任务并清理未提交文件，收到取消确认后调度下一个任务 |
| error | 主机 → 控制端 | code 见下表。鉴权或可靠性不符可直接关闭通道 |

| code | 处理 |
|---|---|
| VERSION / UNSUPPORTED / INVALID | 检查版本、消息类型和结构 |
| NAME / SIZE / LIMIT | 更换名称、减小文件或分批发送 |
| SPACE / EXISTS / IO | 检查空间，换新文件名或检查本地权限 |
| CHANGED / HASH / OFFSET | 源文件变化、校验失败或偏移不一致，重新选择文件 |
| BUSY / CANCELLED | 等待当前选择操作，或用户取消后再发起 |
| EXPIRED | 断点不存在或已过期，重新选择并授权 |

断点仅在主机进程和手机当前页面存活期间有效。主机在无进展 30 分钟后清理，显式终止、权限撤回和访客断开会释放相关任务。暂停时不发送下一块。自动模式在交互、丢包或高 RTT 下收紧发送预算，手工限速进一步取较低值。历史仅保留当前会话最近 20 项，不自动打开收到的文件。旧版 preview-file 仍限制 8 MiB。

## 5. USB 兼容传输

物理调试连接沿用本机授权和八位临时连接码。此传输没有复用 WebRTC 的消息加密，禁止剪贴板、文件及静默重连。控制方向每行一个 UTF-8 JSON，兼容原 OK、AVC_OK、AVC_OK4 信用应答。扩展 hello 在本路径携带 decode、codec。主机向控制端用大端有符号 32 位首字。正数为 JPEG 字节数。负的画质帧率为 −(从 1 开始的档位 × 256 + fps)，档位依次为 360p、720p、1080p、2K。−2001 后为 32 位长度及 JSON 扩展消息。−2000 后为 32 位长度和完整视频访问单元，首字节 bit0 是关键帧，bit1–2 为 0 AVC、1 HEVC、2 AV1。前两者为 Annex B，AV1 为低开销 OBU。旧客户端没有发送扩展时，沿用原 JPEG / AVC。不要将此本地传输暴露到网络。

## 6. 平台实现与构建

- 控制、授权和媒体分别接入 windows/session_v2.py、windows/host.py、windows/video_codecs.py。枚举、剪贴板和文件操作分别封装在 displays.py、text_clipboard.py、transfers.py。控制端的 features.js、recovery.js、sharing.js、transfers.js 负责编排。CodecSupport、TextSync 和 DocumentStore 负责平台能力、前台剪贴板与 SAF。画面数据仍走现有 WebRTC 或 USB 视频路径。硬解能力探测依据 [VideoCapabilities](https://developer.android.com/reference/android/media/MediaCodecInfo.VideoCapabilities)，未用 WebView 进程外特权读取实际解码器。
- 项目构建步骤见 [README](README.md)。在 Windows 项目根目录执行 `python -m unittest discover -s windows/tests -p "test_*.py" -v`。桌面集成测试要求交互式 Windows 桌面和 Edge。修改 aiortc 版本前须重新验证发送器的私有接口、动态 RTP 类型切换、反馈与旧端互通。
- 已启用输出通过 [QueryDisplayConfig 的虚拟输出类型](https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ne-wingdi-displayconfig_video_output_technology) 和驱动名识别。只有系统确认是独立间接虚拟输出才可在未连接时由本机选择并确认模式，先测试再按 [ChangeDisplaySettingsExW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-changedisplaysettingsexw) 动态应用，未设置写注册表选项。普通显示器、克隆路径和仅按名称识别的设备不放行。
- 新建与删除虚拟屏需要正式的 [IDD / IddCx 驱动](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/indirect-display-driver-model-overview)。本版没有可分发的签名 INF/CAT 和经验证的创建、销毁接口。正式自研提交涉及 [Hardware Dev Center 和 EV 证书要求](https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/code-signing-reqs)。评估过 [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) 与 [virtual-display-rs](https://github.com/MolotovCherry/virtual-display-rs)，未打包第三方驱动。引入前需对选定版本做许可及依赖复核，MIT 代码再分发需保留版权与许可，另验发行包签名、驱动更新和系统兼容性。部署须由用户单独同意管理员安装及卸载，测试 Windows 10/11 对应 IddCx 版本、混合显卡、重启与故障回收。不得关闭签名强制或安全启动。现有第三方适配器未被接管。

## 7. 1.5.0 历史构建与实测记录

运行环境为 Windows 11 x64、NVIDIA GeForce RTX 5070 Ti Laptop GPU、AMD Radeon 610M 与 Redmi K70 Pro（23117RK66C）。原版基线来自 Windows 1.4.36 和 Android 1.4.35 配套代码。Windows 使用 Python 3.12.14 和 PyInstaller 构建。控制端使用 JDK 17、Android 35 和原应用签名。应用版本 1.5.0，versionCode 38。

### 测试方法与结果

- 远控联调用当前项目的真实共享服务和手机 WebView。为隔离用户授权记录，桌面联调用临时配置目录，手机联调用独立包名的可调试测试包。通过桌面截图解码实际二维码，把内容交给手机扫码处理函数，检查双方六位数字后操作授权控件。未测试相机实际对焦。测试包已移除。交付 APK 使用正式包名，未启用 WebView 调试，已覆盖安装并冷启动，v2、v3 签名校验通过。交付 EXE 单独启动，二维码可解码，监听端口可用，正常退出后端口释放。
- 只开局域网的直连测试中，当前手机无法直连测试主机的信令端口。开启 WSS 的正常配对流程成功，实际媒体路径显示 LAN。其余多数二维码联调用 ADB reverse 转发 TCP 43729 信令，媒体和数据通道仍由真实 WebRTC ICE 建立。本次未改系统网络、防火墙或驱动配置。无法据此确认此网络不接外网时能完成首次扫码。手动 SDP 另测成功。
- WebRTC 按实际接收统计采五个约 1 秒样本。下表为指定一组短测的中位数。不同轮次的画面变化、设备热状态和网络并未固定，不作为同画面压缩率或端到端延迟基准。

| 组别 | 分辨率及输入目标 | 手机解码 fps 中位数 |
|---|---|---|
| 原版 VP8 | 1280×720 / 60 | 60 |
| 新版 AV1 NVENC | 1280×720 / 60 | 60 |
| 新版 H.264 NVENC | 1280×720 / 60 | 59 |
| 新版 HEVC NVENC | 1280×720 / 60 | 60 |
| 新版 HEVC NVENC | 2560×1440 / 120 | 115，五次依次为 115、121、120、94、110 |

- 实际 720p 各轮表现有波动，开启 WSS 的一次 HEVC 测试中位数为 54 fps。上表不能证明相对 VP8 加速或恒定满帧。2K 组 RTT 10–22 ms，属于网络往返时延。NVENC 三种编码分别按 720p60、1080p120、1440p240、2160p60 进行编码上下文及关键帧探测，均有输出。未验证 240 fps 持续运行和 4K 实时吞吐。AMF、QSV、MF 已实现后端探测，未在其对应 GPU / 驱动环境中完成端到端验证。
- 媒体统计中出现过 c2.qti.avc.decoder、c2.qti.hevc.decoder、c2.qti.av1.decoder。三种编码在同一条 WebRTC 会话内切换，主动报告解码错误时观察到 HEVC → AV1 → H.264 → VP8 的回退顺序。USB 主屏 720p60 三种格式都观察到手机解码 60 fps。副屏切换能改变输出比例，混合显卡路径一轮降至手机解码 19 fps，另一次切屏后统计栏更新滞后。未解决副屏高帧率问题。
- 主显示器 2560×1440、280 Hz、125%，左侧副屏 2560×1600、240 Hz、150%，左上角为 (−2560, 0)。WebRTC 手机切屏无需重建连接，720p 档输出从 1280×720 变为 1152×720。中断共享会话模拟故障后第一次自动重试成功，恢复同一副屏。主机明确停止或手机主动断开后均未自动重连。负坐标边界有单测。没有实拔显示器、测试竖屏真机、实际切换蜂窝网络、改变路由器地址、长时间跨公网压测或测试手机进程被系统终止。
- 本机无可供测试的活动独立虚拟屏。没有安装、删除或调整任何第三方驱动。已验证物理屏拒绝虚拟模式变更。未完成独立虚拟屏创建、销毁、自定义模式注入、会话退出自动回收和异常重启恢复，已有虚拟屏模式设置未在真驱动上测试。
- 剪贴板先用隔离缓冲验证策略，再用 Windows 独立窗口站中的系统剪贴板和手机前台系统剪贴板双向读回含中文、日文、换行、希腊字母及表情的文本，内容一致。手机剪贴板测试前后均为空，未触碰 Windows 日常桌面的剪贴板。
- 文件测试中，手机上传 9,437,207 字节样本和 Unicode 文本。暂停后进度静止，故障前后观察上传偏移 557056 → 622592，下载偏移 622592 → 688128，随后两文件双向校验通过。取消测试未留下目标或部分文件。另用 Android 系统文档选择器实际保存、再选择回传小文本，校验一致。电脑文件选择器在自动化中用隔离目录替代，未手点实际 Windows 文件对话框。未做 8 GiB 实传、磁盘真实耗尽、休眠或进程重启后续传测试。v2 断点不跨进程重启。
- 22 个 Python 测试通过。Windows 交互测试覆盖五个页面、扫码确认与拒绝、旧二维码重放、可信重连、撤销、帧率上限、Classic 切换，以及 100%、125%、150% 界面缩放下的滚轮、拖动与重绘检查。新版手机与 1.4.36 主机用手动 SDP 实测 VP8。去除邀请中的 ns 后，新主机也能接收旧格式邀请并以 VP8 出画。未安装旧版 APK 覆盖手机上的新版。

### 修改文件

| 范围 | 路径 |
|---|---|
| 文档 | README.md、PROTOCOL.md |
| Windows 主机与构建 | windows/host.py、windows/dashboard.py、windows/preferences.py、windows/build.ps1 |
| Windows 媒体和显示器 | windows/video_codecs.py、windows/displays.py、windows/usb_control.py、windows/usb_encoder.py |
| Windows 会话和数据 | windows/session_v2.py、windows/text_clipboard.py、windows/transfers.py、windows/session_tools.py |
| Windows 测试 | windows/tests/test_extensions.py、windows/tests/integration_ui.py |
| Android 入口及构建 | android/AndroidManifest.xml、android/build.ps1、android/Controller.java、android/UsbControl.java |
| Android 平台适配 | android/CodecSupport.java、android/TextSync.java、android/DocumentStore.java |
| Android 会话与界面 | android/assets/index.html、android/assets/operations.js、android/assets/preview.js、android/assets/trust.js、android/assets/features.js、android/assets/recovery.js、android/assets/sharing.js、android/assets/transfers.js |

## 8. 1.6.0 会话能力与新增协议

### 8.1 协商和认证

沿用第 1、2 节的一次性配对、可信设备验证、手动授权和 v2 control 通道。所有控制消息继续使用 UTF-8 JSON，例如 `{"type":"ns","v":2,"op":"privacy","enabled":false}`。以下表格省略这三个公共字段。只有当前已授权会话可操作，断开后重新握手。声明能力不授予权限。

1. 控制端发送 hello，在 features 中声明需要的 hdr、mic、privacy。主机返回本次支持的交集。USB 新增能力只含 hdr。无 features 请求时使用旧版能力集合。旧版不返回相应能力时隐藏或禁用入口，保留原控制和视频。
2. 主机以 advanced 下发对应状态对象。只包含协商的能力，值发生变化时再发送。接收方应按字段合并，不应从缺失的字段推断许可。连接结束时回收状态和媒体通道，麦克风与隐私功能不自动恢复。
3. 网络控制及二进制分片经 WebRTC 的 SCTP / DTLS 传输。麦克风使用协商后的音频媒体轨和 SRTP。USB 遵守第 5 节的本地授权与传输边界，不承载麦克风或隐私指令。未知版本返回 error.code=VERSION，未协商的操作为 UNSUPPORTED。恢复或降级原因使用相应状态的 reason，供显示，不能按其中文字符串分支。无效帧确认及部分非法参数会被忽略。
4. 布尔值为 JSON true / false，时间戳使用整数，宽、高为像素，速率为帧/秒。设备标识均为会话认可的逻辑 ID。encoder、device 和 decoder 的名称只作诊断，协议层不依赖平台驱动名。

### 8.2 HDR

| 方向 | op | 载荷 |
|---|---|---|
| 控制端 → 主机 | hdr | mode 为 auto、on 或 sdr。full 为当前全屏输出意愿。pq 是按 hevc、av1 分组的 [宽,高,最高帧率] 数组，如 `{"hevc":[[1280,720,60]]}`。hlg 是屏幕能力布尔值。退出全屏可只发 mode 和 full=false |
| 主机 → 控制端 | advanced.hdr | source 为 {supported,active,bits,white}，分别为屏幕能力、系统开关、系统报告输出位数与 SDR 白点亮度（nit）。policy 为主机策略。capture 表示本地采集模块存在。mode 为 SDR、mapped 或 PQ。depth 是视频位数，color 为 SDR、BT.709 或 BT.2020 PQ。另有 encoder、reason、confirmed、transport 和 ackMs |
| 控制端 → 主机 | hdrAck | epoch、frame。仅在收到画面呈现回调后发送，按同代最高已呈现帧累计确认。confirmed 表示本代 PQ 流收到呈现确认，ackMs 为发送至主机收到确认的毫秒数，初值 null |
| 控制端 → 主机 | hdrError | 输出失败，请求退回 SDR。新协商可以重试 |

表中 advanced.hdr 等写法表示 op=advanced 的嵌套对象。transport 为 hdr-v1 或 usb-hdr，标明可选传输方式。判断实际输出必须看 mode、depth、confirmed，不能只看 transport、capture 或系统开关。auto 与 on 都要求源屏已开启 HDR、采集可用、全屏可见及两端有共同的 10-bit 模式。on 表达优先请求，不修改系统开关，也不强行提升 SDR。任一端选 sdr 优先。

网络由控制端开设有序可靠的 hdr-v1 DataChannel，主机单向发送编码视频，保留会话控制与音频。HDR 时取代常规 RTP 视频，退出时恢复兼容视频。USB 以有符号大端 i32 −2002、无符号大端 u32 块长、相同的块内容传输。每块先发 30 字节大端头，再接最多 24576 字节数据。

| 偏移 | 格式 | 内容 |
|---|---|---|
| 0 | u8 | 版本 1 |
| 1 | u8 | 低两位 1 为 HEVC Annex B、2 为 AV1 低开销 OBU。bit2 为关键帧，bit3 为 HLG，清零时为 PQ，其余预留为 0 |
| 2、4 | u16 各一 | 宽、高 |
| 6、10 | u32 各一 | 流代 epoch、从 1 起的 frame |
| 14、18 | u32 各一 | 分片偏移、整帧字节数，最大 4194304 |
| 22 | u64 | 主机单调时钟微秒，用于匹配输出，不与手机墙钟相减 |

按顺序从偏移 0 重组。新代或切换格式时以关键帧开始。拒绝不连续、长度不符或超限数据。主机最多等待 3 帧确认，队列超过 256 KiB 时跳帧并请求关键帧，呈现确认超时约 3 秒退回 SDR。有序可靠传输在弱网下可能增加延迟。

Windows 在所选输出上使用 [DXGI DuplicateOutput1](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_5/nf-dxgi1_5-idxgioutput5-duplicateoutput1) 获取线性 scRGB FP16，按 1.0 对应 80 nit 在 D3D11 进行 BT.709 → BT.2020、ST 2084 和有限范围 P010 转换。编码探测对 NVENC、AMF、QSV 逐个验证，检查回读位深和色彩标记。PQ 码流的 primaries / transfer / matrix / range 为 9 / 16 / 9 / 1。控制端检查 HDR10 显示能力与硬件 Main 10 解码档位，使用 [MediaCodec 与 SurfaceView](https://developer.android.com/media/grow/hdr-playback) 输出，检查实际解码色彩标准与传递函数。Android 能识别 HLG 标志，本版 Windows 只发 PQ。合成桌面没有提供原片的逐场景元数据，不生成虚假的 MaxCLL、母版或 Dolby Vision 数据。

预览、禁用 HDR 或没有共同的 10-bit 模式时，FP16 采集保持可用则按系统 SDR 白点在 75% 以上压缩高光，输出 BT.709 8-bit。采集本身失败时退回兼容桌面采集并报告原因，此时不能保证 HDR 源的色调映射准确。

### 8.3 手机麦克风

- 控制端 → 主机的 mic 使用 action=start、stop 或 mute，mute 附 muted 布尔值。主机 → 控制端的 advanced.mic 包含 allowed、enabled、muted、route、device、level、frames、pts。route 为 off、meter 或 virtual。device 是候选录音端点名。level 是 0–100 相对峰值，frames 为已处理音频帧数，pts 为 48000 Hz 时基，尚未收到时为 null。
- 主机默认关闭，连接前由本机开启。手机必须由用户在前台主动打开并通过系统录音许可。媒体从手机采集单声道，通过 Web Audio 应用 0–200% 增益与设备支持的降噪、回声消除、自动增益。上行使用 WebRTC 音轨，优先协商 Opus。抖动与丢包处理交给 WebRTC，主机重采样为 48 kHz 单声道，音频设备回调队列最多保留 4 块，空缺补静音。静音、停止上行和电脑系统声音回传分开控制。后台、断开、撤权时结束手机采集。
- 仅在识别出成对的 [VB-CABLE](https://vb-audio.com/Cable/) WASAPI 端点，且注入端不是默认播放设备时才尝试打开虚拟线。软件应选对应 CABLE Output 录音端。找不到或打开失败时只诊断电平与时间戳，不落盘、不外放。设备名匹配可能受重命名、本地化和格式兼容性影响。
- 自有 NearScreen Virtual Microphone 驱动未签名、未提供。已评估基于 SysVAD 的虚拟录音端点，仍需完善驱动和用户态数据接口、完成 [Windows 驱动签名流程](https://learn.microsoft.com/en-us/windows-hardware/drivers/dashboard/code-signing-reqs)、测试 Windows 10/11 与异常卸载。第三方虚拟音频线也未打包，商业再分发需另行核实授权。安装或卸载驱动应由管理员另行确认，保留安全启动和签名验证。

### 8.4 本地隐私屏幕

- 控制端 → 主机的 privacy 携带 enabled 布尔值。主机 → 控制端的 advanced.privacy 包含 allowed、active、pending、reason、display。先等待 pending 结束，再看 active。可随时请求 enabled=false。
- 默认关闭。必须有可信身份、Windows 总授权和设备单独授权、可用的网络会话及支持的 DXGI 采集。访客、USB、其他采集方式和本地确认过程中不可启用。仅未共享时可增加授权。打开与恢复记录到安全日志。
- 不改变显示拓扑。独立进程在各显示器显示带提示和紧急快捷键的本地层，用 [SetWindowDisplayAffinity](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowdisplayaffinity) 排除采集，并检查返回属性及远程帧采样。需要 Windows 10 2004 或更高和桌面合成。未能注册紧急键或采样失败就恢复。该方式不等同物理断电或独立 IDD，不是安全边界。独占全屏、其他置顶窗口、系统桌面或特殊显卡采集可能使遮挡失效。检测到安全桌面或常见系统确认窗口会主动解除。
- Ctrl + Alt + F10 恢复本地显示，Ctrl + Alt + F11 同时结束共享。会话终止、撤权、切换显示器均触发恢复。主机检查控制心跳，超过 6 秒尝试解除。独立进程在父管道断开、4 秒没有本地心跳或达到 15 分钟时退出。重连必须重新申请隐私模式。

## 9. 1.6.0 构建与验证记录

测试平台为 Windows 11 x64、RTX 5070 Ti Laptop GPU、AMD Radeon 610M 与 Redmi K70 Pro。Windows 包内置用户态 NearHdr.dll 和 PrivacyGuard.exe，与主程序一样未作 Authenticode 签名。没有安装驱动或更改显示拓扑。Android 正式包 1.6.0（39）通过 APK v2、v3 签名验证，在原包上覆盖安装和冷启动成功，核对正式包录音许可仍未授予。临时测试包已移除。

### 测试边界

两端功能联调用隔离的 Windows 配置和同源 Android 测试包。该包改了包名，打开 WebView 调试，并关闭默认 USB 优先，便于选择网络链路。自动化读取电脑实际二维码，替换本地候选地址，借助 ADB 反向端口转发完成本地信令。授权后的媒体和控制走局域网 WebRTC。USB 数据传输另测。不能据此推断相机取景成功率、无转发局域网发现率或公网穿透率。发布包做了独立的安装、启动与打包内容核验，没有在正式包重做全部联调。

| 项目 | 本次观察 |
|---|---|
| 10-bit 测试图 | D3D11 计算着色器灰阶 PQ 与 ST 2084 参考值、红色原色变换、SDR 高光单调性检查通过。硬编码后回读为 10-bit、9/16/9/1 |
| 真实 HDR 桌面 | 两屏初始 HDR 均关闭，仅临时开主屏。Windows 报告其物理输出 8 bit、SDR 白点 240 nit。FP16 桌面经 P010、HEVC Main 10 或 AV1 10-bit 发送。两屏已复核恢复关闭，主屏白点恢复 80 nit |
| 局域网全屏 | 请求 1280×720、60 fps。手机 HEVC 约 52–54 fps、AV1 约 53–54 fps。观察到 c2.qti.hevc.decoder 和 c2.qti.av1.decoder，SurfaceFlinger 报告 BT.2020、ST 2084、有限范围。主机呈现确认往返约 15–31 ms |
| USB 全屏 | 同一目标下，两个 HDR 编码均采样到 60 fps，呈现确认约 16 ms。改用 H.264 后主机状态为 mapped，BT.709 8-bit，手机解码 60 fps。副屏切换后有约 26 fps 的样本 |
| 麦克风 | 用户在测试包授权，主机收到 Opus 48 kHz。一次采样 pts 从 11520 增至 64320，静音后电平为 0，撤销主机许可后停止。仅检查电平和时间戳，不录音、不外放。没有匹配的虚拟音频线，未验证虚拟设备、第三方应用或实际降噪效果 |
| 隐私与恢复 | 未单独授权被拒绝。双屏本地提示窗口均存在，手机仍收到非黑桌面画面。手机主动恢复、模拟 Ctrl + Alt + F10、模拟断线后窗口数均为 0。独立测试中启动守护进程的临时父进程异常退出，约 78 ms 后守护进程结束，残留窗口为 0。未强制终止用户应用 |
| 兼容与数据 | 切换到副屏后模拟中断，自动重连并保留显示器选择。使用隔离文本缓冲验证双向剪贴板与关闭。双向传输 9 MiB + 23 字节文件和 Unicode 文本，验证暂停、断点恢复、SHA-256 和取消清理。下载测到 Android 私有暂存目录，未覆盖用户文件 |
| 测试与打包 | 29 项单元测试通过。桌面集成覆盖授权、拒绝、重放、信任重连与撤权。滚动、缩放 100% / 125% / 150%、日夜模式、开关、选项、撤销、托盘和 Classic 切换通过。打包 EXE 用临时配置实测启动、监听、识别二维码、关闭和端口释放 |

表中手机 HDR 帧率来自呈现回调关联的帧号差，确认往返从主机发送开始计时，不能用作输入到屏幕发光的完整延迟。未用校色仪测量亮度与色差，未验证 HLG 实流、AMD/Intel 10-bit 硬编、不同品牌屏幕、长时间弱网、4K 或 240 fps。未单独测试 F11、系统安全桌面、全部独占显示模式、持续 15 分钟超时或多种故障同时发生。虚拟屏仍只管理已安装且被系统枚举的显示输出。未发布自有显示或麦克风驱动。

### 本次新增或调整的主要文件

| 区域 | 文件 |
|---|---|
| Windows 采集与媒体 | windows/hdr_capture.cpp、hdr.py、displays.py、video_codecs.py、usb_control.py、usb_encoder.py、voice.py |
| Windows 授权、恢复与会话 | windows/privacy_guard.cpp、privacy.py、session_v2.py、host.py、preferences.py、transfers.py |
| Windows UI 与构建 | windows/dashboard.py、glass_controls.py、build.ps1、tests/test_advanced.py |
| Android | android/HdrOutput.java、Controller.java、CodecSupport.java、UsbControl.java、AndroidManifest.xml、build.ps1 |
| 控制界面 | android/assets/advanced.js、features.js、operations.js、trust.js、recovery.js、index.html |
| 说明 | README.md、PROTOCOL.md |
