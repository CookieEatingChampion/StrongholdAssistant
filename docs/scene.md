# 本地场面分析和战斗小人素材

打开「场面分析」，选择「快捷截图」或「导入截图」查看原始截图对应的建议，选择「置顶顾问」打开独立小窗。点击「给个建议」时小窗暂时隐藏，读取一次画面后显示本地规则建议。临时截图用完删除。建议从截图完成起保留 15 秒，操作后要重新点一次。没有持续监控，手动纠错也不会重算原始快照。只在点击导入时修改模拟器，不操作游戏。模型接入与示例见[战术顾问与站位预览](tactics.md)。

## 快捷截图归档

「打开归档」进入 config/agnet-analysis/。每次快捷截图按日期和时间分目录，screenshot.png 为原图，result.json 为原始结果，包含设备、时间、应用版本、状态、候选和错误信息。截图失败时可能仅有错误记录。重新识别在原目录追加 retry-*.json，不覆盖首次结果。手动导入不自动归档。归档仅在本机保存，不自动清理，可自行删除不需要的子目录。

## 场面字段

`scene.json` 使用 720 高度的 Maa ROI。横向位置按屏幕中心、右边缘或实际商品格平移。由 Python 读取节点，复用 Maa OCR 和局部模板匹配。导入时可检测接近 16:9 且有纯色标题栏的 PC 窗口。桌面分析读取商店和费用，原有简要文本入口保留。根据圆弧位置选择标准或紧凑布局，图标内圈颜色判断激活状态，名称和层数分别 OCR。未激活也可能有层数，未识别到的数字保留待确认。归档 bonds 字段保存 name、active、stacks 和 activationOnly。独行、协防干员和调和仅显示激活状态。

等级优先用实拍模板，未覆盖的罗马数字按笔画间距判断。二级和五级当前只有合成笔画测试，仍需真实截图验证。截图中的费用以界面显示为准。实战地图仍需自行核对。当前商店中的人选不能推断为已拥有。

## 内置识别索引

v1.0.20 支持本地 ONNX 干员模型，沿用原有核对页。模型和类别表不随本项目分发。已验证的流形终端 v2.0.14 资源位于其 `app/assets/operator-model/`。保留原始文件名 `sprite-model.onnx` 和 `sprite-model-classes.json`，按以下任一种方式使用：

- 将解压后的 `流形终端` 或 `流形终端-v2.0.14/流形终端` 放在助手根目录或其上一级目录下。
- 把上述两个文件放在助手配置目录的 `scene/operator-model/` 中。配置目录通常是 `config/`。
- 设置环境变量 `STRONGHOLD_SCENE_MODEL_DIR` 指向两个文件所在的目录。设置后仅从该目录读取。

启动识别时检查两个文件的 SHA-256，避免权重与类别顺序错配。当前仅支持已核验的这对文件；缺失、版本不符或推理失败时仍可用内置模板。源码环境在 Windows x64 下用 `requirements.txt` 安装 ONNX Runtime。分发版后端自带运行库。

模型在同一格取四个裁剪，使用完整类别分布复核，结合阶数、模板和本机留样决定是否填名。备战区和场上出现小型主体与数量角标时，证据一致才默认选“忽略”，冲突时显示待确认，仍可改选。分数表示不同来源的支持程度，不等同于正确率。详见[识别策略、离线对照与局限](scene-recognition-v2.md)。

正式版和增量更新随包提供当前赛季的 `assets/scene/<赛季>/units.npz`，安装后离线可用。仅使用匹配所需的 19 × 17 采样点和干员 ID，不包含开发机截图或玩家留样。打包时会启动分发目录中的后端检查索引和各阶候选。识别分数不足时保留候选供人工确认。

## 维护者更新赛季素材

素材来源为 [Stardust-minus/Stronghold-Protocol](https://github.com/Stardust-minus/Stronghold-Protocol)。重新生成需要 Node、本地 Stronghold-Protocol 目录及其已安装的 puppeteer-core、Pixi、Spine、themeSpine.js 和模型。默认使用 Windows Edge，也可用 CHROME_PATH 指定 Chromium 可执行文件。Python 工具需要 NumPy 和 Pillow。在 StrongholdAssistant 根目录运行

```powershell
node tools/render_spine.cjs ../Stronghold-RL/Stronghold-Protocol
.venv\Scripts\python.exe -B tools/index_spine.py
```

浏览器渲染页以离线模式读取本地字节。输出在 debug/spine/赛季名/ 下，manifest.json 记录已生成视角、缺失和错误。每个视角取 8 帧待机姿势和水平镜像，256 × 256 透明 PNG，锚点 (128,208)。索引工具检查非空、裁边和镜像，features.npz 包含相对路径、原图边界和 48 × 48 预乘色缩略图，第四通道是软掩膜。这是生成过程的中间文件。脚本会自动导出精简的 `units.npz`，更新时将该文件一同提交。

本地模型按 charId 匹配。阿米娅保留原阵容键 char_002_amiya，默认使用医疗形态 char_1037_amiya3 的头像、正背面模型、技能与攻击范围。已有素材目录可在渲染命令末尾加 `--missing` 补齐缺失视角，再运行索引脚本。镜匠、截云缺正背面，安洁莉娜、“暴躁铁皮”、浊心斯卡蒂、魔王缺背面。模型覆盖率不代表在游戏截图中的识别准确率。

## 测试

```powershell
$env:PYTHONPATH = (Resolve-Path agent).Path
.venv\Scripts\python.exe -B -m unittest tests.test_scene tests.test_shop_themes tests.test_battle_units
.venv\Scripts\python.exe -B -m tests.test_shop_cards
```

## 准备阶段核对

- P2 和 P3 通过阶数标记和棋盘投影定位场上与备战区，结合内置小人索引给出候选。分数代表图像相似度，不代表正确率。没有索引时可手动核对。遮挡、皮肤、非标准画幅可能导致漏检或误判。装备和召唤物误检可选「忽略」。
- P4 将精锐状态与阶数分开。核对后勾选「留样」并保存，局部样本仅写入 config/scene/ 下的赛季目录。请为同一干员分别提供普通、精锐截图，尽量保持皮肤、站位一致，头顶标记无遮挡。两类参考不齐、分数接近时保留待确认。当前还缺实拍成对验证。
- P5 可修改站位、干员和精锐，漏检可手动补录。姓名和精锐均确认、没有位置冲突后，可导入空白的「无限制站位」棋盘。默认朝右，不导入装备。
实拍留样会额外在 32 × 22 的主体缩略图内做上下左右最多两格的偏移复核。局部相关性达到 0.94 才加入这组候选。实拍强匹配与阶数牌矛盾时保留候选并等待确认。此步骤只复核已定位的目标，不能补回未检测到的格子。验证不同阵容时应将整局截图留作独立测试，同一张图的偏移副本只能测试对齐能力。

## 新截图回放

将完整游戏截图放入 debug/screenshot/scenes/，可按主题建子目录。根目录执行

```powershell
.venv\Scripts\python.exe -B tools/replay_scenes.py
```

默认也读取 debug/screenshot/shop-themes/ 中的旧样本及其裁切清单，跳过名含 spectator 的文件。可在命令后追加目录路径只测试该目录。结果覆盖 debug/scene-report.json，按文件列出场面、候选、分数及错误。named 是自动填写姓名的位置数，未与人工标注比对。原图、回放报告、校正样本和渲染数据不进入 Git。
