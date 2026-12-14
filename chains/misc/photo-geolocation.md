---
name: misc/photo-geolocation
description: 从一张"真实照片"里做地理定位/位置推理（EXIF、水印、路牌、限速标志、GPS）
when_to_use: 附件是手机/相机原图或风景照，题目问"在哪拍的/坐标是多少"，或 flag 需要一段经纬度
categories: [misc]
stages: [掏元数据, 判断是否原图, 抠画面文字, 常识收窄范围, 坐标闭环验证, 输出并提交]
keywords: [exif, gps, 定位, 经纬度, 照片, jpeg, 水印, 路牌, 限速, 门店, 街景]
---

# 照片地理定位（photo geolocation）

## 1. 先把元数据一次性掏干净
```bash
exiftool -a -G1 -s /challenge/distfiles/*.jpg | head -60
python3 - <<'PY'
from PIL import Image, ExifTags
im = Image.open('/challenge/distfiles/x.jpg')
ex = {ExifTags.TAGS.get(k, k): v for k, v in im.getexif().items()}
print({k: ex[k] for k in ex if k in ('Make','Model','DateTime','Software','GPSInfo')})
PY
strings -n 8 /challenge/distfiles/x.jpg | grep -iE 'gps|coord|lat|lon|location' | head
```
- 判据：拿到 `Make/Model`（判断机型与水印风格）、`DateTimeOriginal`（判断是白天/夜间）、`GPSLatitude/GPSLongitude`（多数题会**删掉**它，删了才是让你推理）。

## 2. 判断"这张图有没有被人为处理过"
- `jpegio` 读量化表/DCT 系数（原图 vs 二次压缩的量化表不一样）；`pngcheck -v`；`binwalk`。
- 判据：量化表是相机原厂（质量 ~95、非 8×8 全 1）→ 原图，走"现实定位"；否则先看隐写。

## 3. 把画面里所有可读文字抠出来
- 裁剪 + 放大再 OCR：`convert in.jpg -crop 600x300+0+2250 +repage -resize 200% part.png` → `view_image`。
- 判据：出现**中文路牌/店招/限速牌/公交站名**任一项，就有一个可用于搜索的强锚点。

## 4. 用"物理常识"把范围收窄
- 限速 30 + 双向单车道 + 路边停车 → 老城区支路；限速 60/80 + 高架 → 城市快速路。
- 太阳方位 + 影子长度 → 大致时段（配合 EXIF 时间可判朝向）。
- 植被/建筑风格/车牌颜色 → 省份或城市群。

## 5. 用坐标或地名做闭环验证
- 有 GPS：直接换算成十进制度，检查是否与画面一致（`python3 -c "print(26+33/60+11.59/3600, 106+47/60+54.80/3600)"`）。
- 没 GPS：把锚点（店名+路名）丢进在线地图/搜索引擎验证，别猜。
- 判据：目标点周边 200m 内能对上画面里至少两个元素（店招、路牌、地形），才算定位成功。

## 6. 输出并提交（flag 形态）
- 坐标按题目要求格式化（`26.553219,106.798556` / `N26°33'11.59" E106°47'54.80"`），保留题目给的小数位。
- 若 flag 里含地名，先用地图核一次拼写，再提交；提交时带 evidence（EXIF 行或路牌截图描述）。

## 失败分支
- 只拿到设备型号和水印 → 不要停，回到第 3 步裁图找文字。
- 文字全糊 → 试通道分离/锐化（`convert -channel R -separate`）、超分；再不行换"隐写"假设（jpegio/LSB/拼图）。
- 定位到城市但定不到点 → 用"限速值 + 车道数 + 公交站名"组合再搜一次，别重复同一个查询。
