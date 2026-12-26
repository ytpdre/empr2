# empr — Emilia's PLAYROOM 资产浏览器（修复版）

本仓库是 `ytpdre/usmap-dump` 的**修复版新站**，不覆盖、不改动旧仓库。旧站的 GLB 容器、`manifest.json`、快源链路全部沿用，本次只修两件事：

1. **角色畸变**：模型被拉成长条、顶点飞散。
2. **动画无效**：播放后骨架瞬移、动作缺失或模型整个散开。

线上地址：https://ytpdre.github.io/empr/

## 症状与根因

症状不用多描述，肉眼可见：静态 bind 姿态下模型是完整人形，一旦 `AnimationMixer.play()`，顶点按 LBS 被甩到远处，包围盒从 `77×154×179` 涨到 `320×341×456`。

根因不在 GLB 导出、不在贴图、不在快源，而在 **PSK 与 PSA 的局部空间定义不一致**：

- `tools/gltf/psk2gltf.py` 写入的是 **bind 姿态**下每个骨骼节点的局部 TRS（`Tb / Rb`）。
- `tools/gltf/psa2gltf.py` 把 PSA 的 ANIMKEYS **原样**写成动画通道，未做任何对齐。PSA 每条轨道的数值是**该骨骼在动画首帧的绝对局部值**，其静态基准（rest 基准）与 PSK 的 bind 局部 TRS 并不相同。

实测样本 `5day-SEI_EMI-TIGHTS-BL-m-003_mesh.glb`（96 骨骼 / 20 primitives / 2,963,860 wedge 顶点）+ `anim.glb`（192 通道 / 433 帧）：

| 指标 | 数值 |
| --- | --- |
| 骨骼数 | 96 |
| 动画通道 | 192（96 rotation + 96 translation） |
| 帧数 | 433 |
| 首帧与 bind 旋转偏差 >30° 的骨骼 | 23 条 |
| 需重基的骨骼 | 24 条 |
| 最大平移偏差 | 291.52 单位 |

典型错位骨骼：

| 骨骼 | 旋转偏差 | 平移偏差 |
| --- | --- | --- |
| `Bone02_(3)_1` | 156.7° | 268.92 |
| `Bone01_(1)` | 156.3° | 282.50 |
| `Bone02_(2)_1` | 155.4° | 291.52 |

bind 姿态本身是对的：`W @ IBM ≈ I`，所以问题只出在动画通道的基准上。

## 修法

把动画通道当作**相对首帧的增量**，叠加到网格的 bind 局部 TRS 上：

```
T(t) = Tb + (Tt - T0)
R(t) = Rb * (R0^-1 * Rt)
```

- `Tb / Rb`：bind 姿态下该骨骼节点的局部平移/旋转（由 PSK 决定）。
- `T0 / R0`：动画第 0 帧该骨骼的局部平移/旋转（PSA 自己的基准）。
- `Tt / Rt`：动画第 t 帧的原始值。

平移与旋转**必须同时重基**。只改平移、只改旋转、或只替换偏差超阈值的骨骼，实测都仍然飞散。

修复后 Python LBS 计算包围盒（单位与 GLB 一致）：

| 帧 | 包围盒 |
| --- | --- |
| 0 | 77×154×179（= bind） |
| 60 | 90×181×148 |
| 120 | 74×158×206 |
| 240 | 92×190×156 |
| 360 | 107×141×204 |
| 432 | 77×154×179（= bind） |

96 个关节中 92 个位移 > 2 单位，最大单关节位移 242.9，说明动作本身被完整保留，不是把动画压平。

## 仓库结构

```
index.html                  浏览器（前端修复：budget 内重基动画通道）
manifest.json               模型/动画清单（沿用旧站线上版本，127 meshes / 135 anims）
packs.json                  快源索引（指向 usmap-dump 的 Release 资产，不复制大文件）
tools/animfix.py            离线修复工具：任意 mesh+anim GLB → 修好的 animation GLB
.github/workflows/pages.yml GitHub Pages 部署
```

### 前端修复

`index.html` 在加载 GLB 后、播放动画前做三件事：

1. `emprCaptureBind(model)`：遍历骨架，记下每个骨骼节点的名字与 bind 局部 `position / quaternion`。
2. `emprAlignClip(clip, bind)`：按上面的公式改写 `position` 与 `quaternion` 轨道。
3. 再交给 `AnimationMixer.play()`，状态栏提示已按绑定姿态重对齐的轨道数。

快源逻辑：`packs.json` 给出容器 URL 与每个文件的 `off/len`，先按 Range 请求 **AtomGit 镜像分片**（见下节，需油猴桥或 CORS 可用），失败再对 `github.fxxk.dedyn.io` / `gh.jsdelivr.fyi` **双源竞速**，`gh-proxy.com` 作后备，全部失败才回落 Pages 直连。每一段都校验 206、字节数与长度，任何错误页都不会进 GLTFLoader。Three.js 走 unpkg。

## 加速方案（AtomGit 镜像 + 油猴桥）

GitHub Release 直连与三个 CDN 代理在本机实测都很慢：

| 通道 | 4MB Range 实测 | 说明 |
| --- | --- | --- |
| GitHub Release 直连 | 超时 / 约 64 KB/s | 302 到 release-assets，基本不可用 |
| `gh-proxy.com` | 超时 | 不稳定 |
| `github.fxxk.dedyn.io` | 206，约 235 KB/s | 可用 |
| `gh.jsdelivr.fyi` | 206，约 257 KB/s | 可用 |
| **AtomGit 分片直链** | **206，8MB / 1.23s ≈ 6.8 MB/s** | 快约 27 倍，但**无 `Access-Control-Allow-Origin`** |

AtomGit 直链快但缺 CORS，浏览器 `fetch` 会被拦，因此加一层用户脚本桥：

1. 安装 [empr-bridge.user.js](./empr-bridge.user.js)（Tampermonkey / Userscripts 均可）。
2. 脚本用 `GM_xmlhttpRequest` + `@connect atomgit.com`、`@connect file-cdn.gitcode.com` 发起带 `Range` 的请求，暴露 `window.__emprBridge.fetchRange(url, start, end)`，并校验长度。
3. 页面启动时 `loadMirror()` 读 `atomgit.json`；检测到桥就把 AtomGit 排在源首位，没装脚本则整条链路与原来完全一致，只在 HUD 提示可选安装。

### v1.2.1（2026-12-26）：桥「已启用却没效果」的根因修复

- **根因**：旧脚本 `@match` 只有 `https://ytpdre.github.io/empr/*`，不覆盖 `/empr2/`，因此在 empr2 页面上脚本根本不会注入，页面自然一直显示「跨域加速未启用」。现改为 `https://ytpdre.github.io/*`，同时覆盖 empr / empr2。
- `@connect` 补齐 `*.atomgit.com`、`gitcode.com`、`*.gitcode.com`、`*.atomgit.net`；取流前先校验域名授权，缺授权时把原因抛给页面，不再静默失败。
- 全局对象带 `version` / `name`，并派发 `empr-bridge-ready` 事件 + 写 `data-empr-bridge` 标记；页面侧同时轮询兜底，**脚本晚注入或刚装完刷新也能自动识别**。
- 页面检测改为**先用桥真实取 64KB** 做端到端验证：成功显示「油猴桥 v1.2.1 直读 AtomGit」，失败显示具体原因（如 `GM_xmlhttpRequest 不可用`）并给出安装/更新入口。
- 新增 `@updateURL` / `@downloadURL`，管理器可自动检查更新。**已装旧版（1.0.x）的请点一次页面 HUD 上的「安装/更新油猴脚本」重装**，旧版没有更新地址不会自动升级。
- 手机端用 Safari「Userscripts」类扩展时若无 `GM_xmlhttpRequest`，页面会明确提示该原因，此时需换 Tampermonkey / Violentmonkey。

### 镜像分片

`usmap-glb.bin`（1004.7 MB）按 200 MB 不跨包切分，上传到 AtomGit `aztcd/motion` 的 Release tag **empr**：

| 资产 | 大小 |
| --- | --- |
| `usmap-glb.part000` … `part004` | 各 209,715,200 B |
| `usmap-glb.part005` | 4,921,448 B |

`atomgit.json` 是索引（`base`、`total`、`chunks[].off/size`），前端按全局偏移自动跨分片拼接，单次请求仍只取目标模型那几十 KB～十几 MB。

重建镜像：在 Actions 里跑 **Mirror to AtomGit**（`workflow_dispatch`），可选 `chunk_mb`（默认 200）与 `verify_only`。流程为下载容器 → 切片 + 索引 → `tools/atomgit_upload.py` 上传 → 提交 `atomgit.json` → 校验远端尺寸。需要仓库 secret `ATOMGIT_TOKEN`。

> 注意：workflow 内部用 `GITHUB_TOKEN` 提交 `atomgit.json` 不会触发其它 workflow（GitHub 防递归），提交后需手动 **Deploy Pages** 或推一次普通 commit。

### AtomGit 镜像站

`pages/empr/` 同步了一份站点文件（`index.html`、`manifest.json`、`packs.json`、`atomgit.json`、`empr-bridge.user.js`）。在 AtomGit 仓库设置里开启 Pages 并把目录指向 `pages/empr`，即可得到 `https://<用户名>.atomgit.net/motion/...` 的国内镜像站；桥脚本的 `@match` 已覆盖 `*.atomgit.net`。

## 实测（线上无头浏览器，1280×800）

| 场景 | 首模型取流 | 说明 |
| --- | --- | --- |
| 未装脚本（代理） | 2,875,980 B / 6,889 ms ≈ 0.42 MB/s | 走 `github.fxxk.dedyn.io` |
| 装脚本（AtomGit 桥） | 2,875,980 B / 575 ms ≈ 5.0 MB/s | 走 `atomgit+bridge`，快约 12 倍 |
| 装脚本 · 大模型 | 18,503,416 B / 1,791 ms ≈ 10.3 MB/s | 跨分片读取正常 |

动画修复在两种链路下都生效（`134 条骨骼轨道已按绑定姿态重新对齐（TX+RX）`，`tracks n=134 d=14.4`）。控制台仅剩 `texmap.json` 404（外置贴图索引缺失，与加速无关）。

### 离线修复工具

```bash
python tools/animfix.py --mesh char.glb --anim anim.glb --out anim_fixed.glb
python tools/animfix.py --mesh char.glb --anim anim.glb --report
```

输出的是**仅含动画**的 GLB（generator 标记 `empr-animfix`），用于替换原动画文件，不改动网格本体。

## 与旧仓库的关系

- 旧站 `ytpdre/usmap-dump` 保持原样可用，本仓库不覆盖它。
- 大文件没有搬家：`packs.json` 仍指向旧仓库 Release 的 `usmap-glb.bin`，避免重复存储与二次上传。
- 本仓库只承载前端修复、离线工具与文档。
