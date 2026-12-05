# ImgSeal

**给图片的局部区域加密，凭密码还原。其余部分原样保留。**

一张图里只遮住想遮的地方 —— 打码后的图可以直接发出去，原图信息用 AES-256-GCM 加密留在文件里。对方拿到密码才能把那一块还原。

![封存页](docs/screenshot-seal.png)

---

## 它解决什么

普通的「打码」是不可逆的：一旦发出去，那块内容就没了。

普通的「加密」是整张图变乱码：收图的人根本看不出这是一张什么图。

ImgSeal 走第三条路：

```
发给别人   →  一张正常的、局部打码的图
你手上     →  同样的图 + 密码，随时能还原
```

适合「预览可以公开、原图需要授权」这类场景。

---

## 快速开始

### 用打包版（Windows）

1. 下载 Release 里的 `ImgSeal-vX.Y-win64.zip`
2. 解压，双击 `ImgSeal.exe`

> 必须**整个文件夹一起用** —— 只把 exe 拿出来会缺 `_internal\` 起不来。
>
> 首次运行 Windows 会弹「已保护你的电脑」（未签名提示），点「更多信息 → 仍要运行」。

### 从源码跑

```bash
pip install -r requirements.txt
python imgseal_gui.py
```

需要 Python 3.9+。

### 用 Android 版

1. 下载 Release 里的 `ImgSeal-vX.Y-android.apk`
2. 装到手机上（Android 10 / API 29 及以上）

> **国产系统会拦「未知来源」安装**（一加/OPPO 的 ColorOS、小米的 MIUI、vivo 的 OriginOS 都有各自的联网校验）。装不上时：
>
> - 关掉 **设置 → 密码与安全 → 系统安全 → 外部来源应用安装 → 联网安装校验**
> - 或者用 ADB：`adb push xxx.apk /data/local/tmp/` 再 `adb shell pm install -r -t /data/local/tmp/xxx.apk`

---

## 用法

### 封存（做一张要密码才能看的图）

1. **打开图片** —— 点左上按钮，或**直接把图片从资源管理器拖进窗口**
2. **框选** —— 在图上按住左键拖动，框出要遮的区域；可以框多块
3. **右键点某个框**可以删掉它
4. 选打码样式（马赛克 / 高斯模糊 / 纯色块）和强度
5. 输两次密码（至少 6 位）
6. 点**封存并导出**

产出两个文件：

```
photo_sealed.png     打码图 —— 发出去的就是这张
photo_sealed.key     密钥文件 —— 收图人解锁要用
```

### 解锁

切到「解锁」页 → 选封存图 → 输密码 → 解锁。

如果图片被改过名（比如微信保存成 `photo_sealed(1).png`），点**「指定 .key」**手动选那个 key 文件即可。

### 导出位置

工具顶部有「输出到」一栏：

- 默认**跟源图同目录**
- 点**「更改」**可以指定一个固定导出目录
- 勾选**「每张图单独建子文件夹」**（默认开启）→ 每张图一个文件夹，图片和 key 不会混在一起

子文件夹用源图名命名，重名时自动加 `_1`、`_2`。

---

## 发送方式

| 渠道 | 发什么 |
|---|---|
| 网盘、邮件附件、U 盘 —— **原文件直传** | 只发 `.png` 就够（密文内嵌在 PNG 私有块里） |
| 微信、QQ、微博等**会二次压缩**的平台 | 图片和 `.key` **都要发**，且都要选「以文件方式」发送 |

原因：PNG 私有块（`imgseal` chunk）在图片被重新编码时会丢失。`.key` 文件是这种场合的兜底 —— 只要两个文件有一个在，都能解锁。

---

## Android 版

手机端目前只做**解锁**（加密在电脑上做）。

流程：

```
选图  →  自动读图里的密文  →  输密码  →  解锁  →  存相册
```

**「自动找 key」在 Android 上的实际行为**：优先用 PNG 内嵌的密文 —— 只要图片是以**原文件**方式传过来的（网盘、微信「发文件」、邮件附件、数据线），密文就在图里，什么都不用找。

如果图片被平台压缩过（微信直接发图、微博发图），内嵌块会丢，此时点「**选 .KEY**」手动指定 key 文件。

> 为什么不能像桌面版那样自动扫同目录？Android 的分区存储不允许一个应用凭一张图片的 URI 去读取同目录下的其他文件。这是系统限制，绕不过去。

### 数据是否互通

桌面版封存 → 手机解锁，**逐像素一致**（已在真机上验证：800×1200 测试图，`diff_bbox = None`）。

两边用的是同一套格式：AES-256-GCM + PBKDF2-HMAC-SHA256 200,000 轮 + `imgseal` tEXt 块。

一个实现细节：Java 的 `PBEKeySpec` 按 PKCS#5 把每个字符截成低 8 位，和 Python 的 `password.encode("utf-8")` 对不上 —— 所以 Android 端是手写 HMAC-SHA256 迭代做 PBKDF2 的。**中文密码只有这样才能跨平台解开。**

---

## 技术细节

### 加密

| 项 | 值 |
|---|---|
| 算法 | AES-256-GCM |
| 密钥派生 | PBKDF2-HMAC-SHA256，200,000 轮，16 字节随机 salt |
| nonce | 12 字节，每次随机 |
| 认证 | GCM tag —— 密码错误或文件被改过会明确失败，不会解出花屏 |

所有框选区域的原始像素按顺序拼成一段字节流，整体加密。区域的位置和尺寸作为 AAD 参与认证，密文被挪到别的位置会解不开。

### 文件格式

**PNG 内嵌**：密文写在名为 `imgseal` 的私有 chunk 里，内容是 base64 编码的 payload：

```
MAGIC(8) | headerLen(4) | header(JSON) | salt(16) | nonce(12) | ciphertext
```

header 里有画布尺寸和每个矩形的坐标。

**.key 文件**：同样的 payload 原样存一份，纯二进制。

加载时的优先级：**显式指定的 .key > PNG 内嵌块 > 同名 .key**。

### 打码方式

| 模式 | 效果 | 说明 |
|---|---|---|
| 马赛克 | 像素块化 | 默认，最像常见的打码 |
| 高斯模糊 | 柔化 | 看起来自然，但边缘可能泄露轮廓 |
| 纯色块 | 完全遮挡 | 最彻底，明显是「故意遮住」 |

打码只影响导出图的外观。**原始像素永远完整地存在密文里** —— 换哪种打码都不影响还原结果。

---

## 安全边界（请读完再用）

**这套方案的定位是「别人看不见」，不是「别人拿不到」。**

- 密文和图片在同一个文件里。拿到文件的人可以离线暴力破解 —— **安全性完全取决于密码强度**
- 密码错了会失败，但**弱密码挡不住字典攻击**。请用 12 位以上、含大小写和数字的密码
- 图片本身如果已经公开过（比如原图在网上流传），加密没有意义
- **真正不能外流的东西，不要发出去**。任何加密工具都不能替代「不发送」这个决定

已实现的防护只有一条但很实在：**AES-GCM 的认证标签** —— 密码错误时明确报错，不会给你一张看起来像模像样、实际是随机噪点的「还原图」。

---

## 从源码构建

```bash
pip install -r requirements.txt pyinstaller

# 注意：必须用 --onedir，--onefile 在部分 Windows 环境会因临时目录权限失败
pyinstaller --noconfirm --onedir --windowed --name ImgSeal \
            --collect-all tkinterdnd2 imgseal_gui.py
```

产物在 `dist/ImgSeal/`。

`--collect-all tkinterdnd2` 不能省 —— 拖拽功能依赖它自带的原生 `tkdnd` 库，不加这个参数运行时找不到。

### 构建 Android 版

Android 端**不用 Gradle**，走手工链：`javac → d8 → aapt2 → aapt → zipalign → apksigner`。这样只需要 JDK 和 Android SDK 的 build-tools，不需要整台机器装 Gradle。

```powershell
set ANDROID_SDK_ROOT=C:\Android\sdk
set JAVA_HOME=C:\Java\jdk-17
cd android
powershell -ExecutionPolicy Bypass -File build.ps1
```

产物在 `android/out/imgseal_v*.apk`。

**需要**：`build-tools;35.0.0` 和 `platforms;android-29`。

**签名**：
- 设了 `IMGSEAL_KS` / `IMGSEAL_KS_ALIAS` / `IMGSEAL_KS_PASS` 三个环境变量 → 用你自己的 keystore 签
- 没设 → 首次构建自动生成 `android/debug.jks`（自签名，仅供本地安装测试）

> `debug.jks` 已在 `.gitignore` 里。**永远不要把 keystore 提交到仓库。**

### 依赖

| 包 | 用途 |
|---|---|
| Pillow | 图像处理、打码 |
| cryptography | AES-GCM、PBKDF2 |
| tkinterdnd2 | 文件拖放（可选，缺了就不能拖，其他功能正常） |

---

## 已知限制

- 只处理静态图片，不支持动图（GIF / WebP 动图会被截成第一帧）
- 框选的是矩形，不支持画笔 / 套索
- 一次只能处理一张图
- 没有历史记录 / 批量模式
- 密码无法找回 —— 忘了就真解不开（这也是它该有的样子）
- **Android 版目前只能解锁，不能封存**（手机上的框选交互没做）
- Android 上内嵌块丢失时必须手动选 `.key`，无法自动扫同目录（系统分区存储限制）

---

## 许可

MIT。见 [LICENSE](LICENSE)。
