# 本地场面分析和战斗小人素材

打开独立的「场面分析」，选择「快捷截图」使用设置中的截图设备，或选择「导入截图」读取本机文件。推荐完整游戏画面，不要包含其他窗口。识别页中的「复制纯文本」只复制分析结果。不写入开局历史，仅在点击导入时修改模拟器。当前流程没有模型服务、网络上传或游戏操作。

## 快捷截图归档

「打开归档」进入 config/agnet-analysis/。每次快捷截图按日期和时间分目录，screenshot.png 为原图，result.json 为原始结果，包含设备、时间、应用版本、状态、候选和错误信息。截图失败时可能仅有错误记录。重新识别在原目录追加 retry-*.json，不覆盖首次结果。手动导入不自动归档。归档仅在本机保存，不自动清理，可自行删除不需要的子目录。

## 场面字段

`scene.json` 使用 720 高度的 Maa ROI。横向位置按屏幕中心、右边缘或实际商品格平移。由 Python 读取节点，复用 Maa OCR 和局部模板匹配。导入时可检测接近 16:9 且有纯色标题栏的 PC 窗口。商品按从右到左的槽位编号，购买留下的空位不压缩。未读出的数值标为待确认。盟约只列出 OCR 与本地词典匹配的名字，未显示的盟约不能推断为零层。商店收起和战斗时不沿用之前的商品与费用。

等级优先用实拍模板，未覆盖的罗马数字按笔画间距判断。二级和五级当前只有合成笔画测试，仍需真实截图验证。截图中的费用以界面显示为准。实战地图仍需自行核对。当前商店中的人选不能推断为已拥有。

## 离线素材生成

需要 Node、本地 Stronghold-Protocol 目录及其已安装的 puppeteer-core、Pixi、Spine、themeSpine.js 和模型。默认使用 Windows Edge，也可用 CHROME_PATH 指定 Chromium 可执行文件。Python 工具需要 NumPy 和 Pillow。在 StrongholdAssistant 根目录运行

```powershell
node tools/render_spine.cjs ../Stronghold-RL/Stronghold-Protocol
.venv\Scripts\python.exe -B tools/index_spine.py
```

浏览器渲染页以离线模式读取本地字节。输出在 debug/spine/赛季名/ 下，manifest.json 记录已生成视角、缺失和错误。每个视角取 8 帧待机姿势和水平镜像，256 × 256 透明 PNG，锚点 (128,208)。索引工具检查非空、裁边和镜像，features.npz 包含相对路径、原图边界和 48 × 48 预乘色缩略图，第四通道是软掩膜。供本机候选匹配使用，不随发布包分发。

本地模型按 charId 匹配。镜匠、截云、阿米娅缺正背面，安洁莉娜、“暴躁铁皮”、浊心斯卡蒂、魔王缺背面。未使用其他职业或形态顶替。模型覆盖率不代表在游戏截图中的识别准确率。

## 测试

```powershell
$env:PYTHONPATH = (Resolve-Path agent).Path
.venv\Scripts\python.exe -B -m unittest tests.test_scene tests.test_shop_themes tests.test_battle_units
.venv\Scripts\python.exe -B -m tests.test_shop_cards
```

## 准备阶段核对

- P2 和 P3 通过阶数标记和棋盘投影定位场上与备战区，结合本机小人索引给出候选。分数代表图像相似度，不代表正确率。没有索引时可手动核对。遮挡、皮肤、非标准画幅可能导致漏检或误判。装备和召唤物误检可选「忽略」。
- P4 将精锐状态与阶数分开。核对后勾选「留样」并保存，局部样本仅写入 config/scene/ 下的赛季目录。请为同一干员分别提供普通、精锐截图，尽量保持皮肤、站位一致，头顶标记无遮挡。两类参考不齐、分数接近时保留待确认。当前还缺实拍成对验证。
- P5 可修改站位、干员和精锐，漏检可手动补录。姓名和精锐均确认、没有位置冲突后，可导入空白的「无限制站位」棋盘。默认朝右，不导入装备。
- P6 点击「顾问文本」预览本地整理的纯文本。按已持有干员、核心和商店交集检索本地阵容库，最多列出三条不同来源及版本信息。余额按每个动作单独计算，不能直接组合执行。复制后由用户决定如何使用，应用不发送请求给大模型。

## 新截图回放

将完整游戏截图放入 debug/screenshot/scenes/，可按主题建子目录。根目录执行

```powershell
.venv\Scripts\python.exe -B tools/replay_scenes.py
```

默认也读取 debug/screenshot/shop-themes/ 中的旧样本及其裁切清单，跳过名含 spectator 的文件。可在命令后追加目录路径只测试该目录。结果覆盖 debug/scene-report.json，按文件列出场面、候选、分数及错误。named 是自动填写姓名的位置数，未与人工标注比对。原图、回放报告、校正样本和渲染数据不进入 Git。
