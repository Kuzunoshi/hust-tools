# NOTES · hust-tools

> 路线、进度、当前状态与待决事项。每完成一个可验证节点追加一次。

## 当前状态（2026-10-20）

- 已完成：`AGENTS.md` 由 6 行登记信息改写为维护规则版（声明块 + 结构 / 登记规则 + 硬约束 +
  坑）；原登记信息迁入本文件「项目身份」。
- 进行中：无。
- 未开始：`Location` 的 API Key 改法与其余工具的测试补全（见待决）。

## 项目身份（迁移自原 `AGENTS.md`）

- GitHub 用户名：`M1zukiri`
- 仓库地址：https://github.com/M1zukiri/hust-tools
- 默认分支：`main`；远程 `origin` 指向 `github.com/M1zukiri/hust-tools`。

用户名与仓库地址已出现在公开 README 中，按脱敏规则可保留。

## 工具清单（迁移自根 `README.md`）

| 工具 | 一句话用途 | 入口 |
| --- | --- | --- |
| `Eye_map` | 生成正弦波眼图 | `python eyemap.py` |
| `File_2_md` | 各类文件转 Markdown（DOCX/PPTX/XLSX/PDF/HTML/图片 OCR） | `python file2md.py <文件>` |
| `File_converter` | 图片 / 音频 / 视频格式互转 | `python converter_cli.py <源后缀> <目标后缀>` |
| `Location` | 地图关键词模糊定位（高德 POI，密度极大值） | `python main.py`（需高德 Key） |
| `Lrc_match` | 歌词修复 / 格式转换 / 乱码修复 | `python main.py` |
| `Png_2_Gif` | 水平精灵图分割为 GIF | 改脚本内 `input.png` 路径后运行 |
| `Tree_maker` | 生成目录树文本 | `python tree_maker.py -d <深度>` |
| `Pdf_Tool` | PDF 页面提取 / 合并 / 图片转 PDF | `python pdf_tool.py <extract\|merge\|convert> ...` |
| `bilidown` | B 站视频 / 音频下载（v1.1 登录 + 会员清晰度档位） | `python bilidown.py <链接>` |
| `qmc_convert` | QQ 音乐 mflac/mgg 转 FLAC/OGG | `python qmc_tool.py <文件或文件夹>` |

`Gal_Extractor` 已迁出到 `M1zukiri/Gal-Extractor`，不在本仓库维护。

## 进度记录

### 2026-12-22

- MediaDesk 支持扫码登录、分集与画质选择、封面和音频独立下载、批量音频转换及 Windows 独立版构建。
- 已通过 25 项离线测试和 Windows 独立版启动自检。真实扫码及在线下载仍需联机验证。

### 2026-11-26

- 完成：新增 `qmc_convert`（QQ 音乐 QMC1/QMC2 解密）。EncV2 / QTag / V1 尾部离线可解；
  musicex 尾部（QQ 音乐 ≥ 19.57）通过读取运行中客户端进程的 authst 调用官方
  `music.vkey.GetEVkey` 获取 ekey。
- 验证：`qmc_decrypt.py selftest` 8 项全部通过（对照 qmc-decoder 的测试向量）；实测 575 个
  加密文件成功 533（152 离线 + 381 走 API），输出 473 FLAC + 60 OGG，头部校验 0 异常；
  GBK 控制台下 exit 0，无 UnicodeEncodeError。
- 已知限制：42 个文件因歌曲在服务器端换源/重新上架，旧 songmid 已失效，无法取得对应 ekey。

### 2026-10-20

- 完成：Phase C 改写。原 `AGENTS.md`（6 行 / 98 B）只有账号与仓库地址，迁入本文件；
  `AGENTS.md` 新建为工具集维护规则，内容来自根 `README.md`、`setup_env.bat`、`.gitignore`、
  `git log` 与各工具目录实况。
- 验证：根 README 索引表 9 行与目录实况逐个对上；`setup_env.bat` 的包分组
  （pillow / pydub / numpy / matplotlib / requests、ffmpeg-python、pypdf、file2md 一组）
  与各工具 `README.md` 的依赖描述一致；`bilidown` 4 个测试文件确认为 `unittest` 风格。
- 下一步：处理 `Location` 硬编码 Key（见待决）。

## 待决事项

- [ ] `Location/main.py:252` 的高德 API Key 硬编码并已进入公开仓库 —— 阻塞原因：需要用户先到
      高德控制台**吊销/轮换**该 Key，再改代码为读环境变量或本地配置；本轮只记录不动代码。
- [ ] 依赖声明两套并存 —— `setup_env.bat` 与三个工具自带的 `requirements.txt`
      （`File_2_md`、`Pdf_Tool`、`bilidown`）谁为准。阻塞原因：两者内容有交集但不完全一致，
      需要一次实机安装验证才能合并。
- [ ] `File_converter` 的未提交改动与 `.bak` 文件 —— 工作区有 `audio_converter.py`、
      `converter_cli.py` 的修改（未提交）与两份 `.bak`。阻塞原因：不是本轮产生的改动，
      按纪律保持未暂存，是否提交由用户决定。
- [ ] 工具数增长后的入口统一 —— 现在「无参数 / 命令行参数 / 改脚本内路径」三种并存。
      阻塞原因：统一入口属重构，需用户决定是否值得做。
- [ ] `docs/superpowers/` 是否保留 —— 里面是 2026-08-11 的 bilidown 计划与设计稿。
      阻塞原因：删除需授权；保留则继续当过程文档，不登记进索引表。

## 历史结论

- 2026-10-20：确认本仓库有 9 个可运行工具、`bilidown` 有 unittest 测试、无 CI、无统一构建；
  因此声明 `modes: engineering`、`stacks: python`、`platforms: windows`。
- 2026-08-11：`bilidown` v1.1 增加登录流与会员清晰度档位，并做 GBK 安全的二维码渲染
  （UTF-8 半块字符 → ASCII 回退）；这些提交确立了「控制台输出必须 GBK 安全」的约定。
