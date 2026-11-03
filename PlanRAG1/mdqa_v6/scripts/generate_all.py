#!/usr/bin/env python3
"""
MDQA v3.1 — 红方军事决策问答生成器
两大类：蓝方来袭→红方拦截决策 / 红方主动打击蓝方
"""
import json, os, random, math, itertools
random.seed(42)
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(BASE, "output")
os.makedirs(OUT, exist_ok=True)
MACH = 340

# ============================================================
# 数据定义
# ============================================================
RED_MISSILES = [
    ("RM01","鹰击-18反舰导弹","亚超结合反舰",0.8,3.0,540,"亚超结合",7,0.1,"主动雷达末制导","亚超结合"),
    ("RM02","鹰击-12超音速反舰导弹","超音速反舰",3.0,4.0,400,"高低弹道",15,0.2,"主动雷达末制导","掠海突防"),
    ("RM03","鹰击-62远程反舰导弹","亚音速反舰",0.8,0.8,400,"低空弹道",10,0.3,"主动雷达末制导","掠海突防"),
    ("RM04","鹰击-83K空射反舰导弹","亚音速反舰",0.9,0.9,180,"低空弹道",5,0.1,"主动雷达末制导","掠海突防"),
    ("RM05","Kh-31A超音速反舰导弹","超音速反舰",2.5,3.5,160,"高低弹道",10,0.15,"主动雷达末制导","高空俯冲"),
    ("RM06","P-800缟玛瑙反舰导弹","超音速反舰",2.2,2.5,300,"高低弹道",10,0.2,"主动雷达末制导","掠海突防"),
    ("RM07","长剑-10K巡航导弹","巡航导弹",0.8,0.8,1500,"低空弹道",30,0.1,"惯导加卫星加地形匹配","掠海突防"),
    ("RM08","Dong Feng-11","短程弹道导弹",6.0,6.0,600,"弹道",0,0.5,"惯导加卫星","弹道突防"),
    ("RM10","Dong Feng-11A","短程弹道导弹",6.0,6.0,600,"弹道",0,0.5,"惯导加卫星","弹道突防"),
    ("RM14","Yingji-18(Eagle Strike)","反舰巡航导弹",3.0,3.6,540,"高低弹道",15,0.1,"主动雷达末制导","低空突防"),
    ("RM15","DF-12(M20)","弹道导弹",0.0,0.0,280,"弹道",0,0.5,"惯导加卫星","机动飞行"),
    ("RM19","Ju Lang-2","弹道导弹",6.0,6.0,8000,"弹道",0,0.5,"惯导加卫星","突防诱饵"),
    ("RM21","DF-17","高超音速导弹",0.0,0.0,0,"弹道",0,0.3,"惯导加卫星","高超音速滑翔"),
    ("RM22","Hong Niao-1A","巡航导弹",0.8,0.8,600,"低空弹道",7,0.1,"主动雷达末制导","低空突防"),
    ("RM24","Hong Niao-2A","巡航导弹",0.8,0.8,1800,"低空弹道",7,0.1,"主动雷达末制导","掠海突防"),
    ("RM27","Hong Niao-3A","巡航导弹",0.8,0.8,3000,"低空弹道",7,0.1,"主动雷达末制导","掠海突防"),
    ("RM29","YJ-12","反舰巡航导弹",0.8,0.8,450,"低空弹道",7,0.1,"主动雷达末制导","掠海突防"),
    ("RM34","长剑-100(CJ-100)","超音速巡航导弹",1.0,1.0,4000,"高低弹道",0,0.3,"惯导加卫星","全程超音速突防"),
    ("RM35","东风-21","弹道导弹",0.0,0.0,2000,"弹道",0,0.5,"惯导加卫星","弹道突防"),
    ("RM36","东风-26","反舰弹道导弹",0.0,0.0,5000,"弹道",0,0.1,"雷达末制导","弹道突防"),
    ("RM37","DF-21D","反舰弹道导弹",0.0,0.0,0,"弹道",0,0.5,"雷达末制导","弹道突防"),
    ("RM38","DF-26B","反舰弹道导弹",0.0,0.0,0,"弹道",0,0.5,"雷达末制导","弹道突防"),
]

RED_PLATFORMS = [
    ("RP01","岸基鹰击-18发射营","岸基导弹营",0,8,"车载发射箱"),
    ("RP02","岸基鹰击-62发射营","岸基导弹营",0,6,"车载发射箱"),
    ("RP03","052D型导弹驱逐舰","驱逐舰",30,64,"垂直发射系统"),
    ("RP04","055型万吨驱逐舰","驱逐舰",30,112,"垂直发射系统"),
    ("RP05","093型攻击核潜艇","核潜艇",33,6,"鱼雷发射管"),
    ("RP06","轰-6K远程轰炸机","轰炸机",470,6,"翼下挂架"),
    ("RP07","歼-16多用途战斗机","歼击轰炸机",1100,12,"翼下挂架"),
    ("RP09","052D型(旅洋III级)","导弹驱逐舰",30,64,"垂直发射系统"),
    ("RP10","052DL型驱逐舰","导弹驱逐舰",30,64,"垂直发射系统"),
    ("RP11","054A型护卫舰","护卫舰",29,32,"垂直发射系统"),
]

BLUE_TARGETS = [
    ("BT01","尼米兹级航空母舰","航空母舰",100000,5,100,30),
    ("BT02","伯克级驱逐舰","驱逐舰",9800,4,40,31),
    ("BT03","提康德罗加级巡洋舰","巡洋舰",9800,5,50,32),
    ("BT04","星座级护卫舰","护卫舰",7300,3,25,26),
    ("BT05","供应级补给舰","补给舰",48000,1,30,20),
    ("BT06","卡尔文森号航空母舰","航空母舰",100000,5,100,30),
]

# 蓝方武器（作为来袭威胁参数）
BLUE_WEAPONS = [
    ("BW01","SM-2 Block IIIB","防空导弹",167,10,3.5,20000,30,10,1,"半主动雷达加红外双模",2.1),
    ("BW02","SM-6 Block I","防空导弹",240,15,3.5,33000,15,8,1,"主动雷达末制导",4.3),
    ("BW03","SM-3 Block IIA","防空导弹",700,50,13.2,1050000,70000,15,1,"红外动能杀伤",36.0),
    ("BW04","ESSM Block II","防空导弹",50,1.5,4.0,15000,5,6,1,"主动雷达末制导",1.8),
    ("BW05","RIM-116海拉姆Block2","防空导弹",15,0.5,2.8,5000,2,3,2,"被动射频加红外双模",0.9),
    ("BW06","密集阵Block 1B","近防炮",1.5,0.1,0,1500,0,2,0,"自主雷达跟踪",0),
    ("BW07","AN/SLQ-32(V)6","电子战",30,0,0,50000,0,1,0,"电子干扰",0),
    ("BW08","Nulka有源诱饵","诱饵",5,0,0,200,0,2,5,"射频模拟",0.5),
]

BLUE_SHIPS = [
    ("BS01","伯克级Flight IIA驱逐舰",96,3,370,100,2,1,"SLQ-32(V)6"),
    ("BS02","伯克级Flight IIA驱逐舰",96,3,370,100,2,1,"SLQ-32(V)6"),
    ("BS03","提康德罗加级巡洋舰",122,4,370,120,2,1,"SLQ-32(V)3"),
    ("BS04","提康德罗加级(CSV)",122,4,370,120,2,1,"SLQ-32(V)3"),
    ("BS05","伯克III级(阿利伯克级)",96,3,370,100,2,1,"SLQ-32(V)6"),
    ("BS06","DDG-51~90(阿利伯克级)",90,3,370,100,2,1,"SLQ-32(V)6"),
    ("BS07","DDG-91~124(阿利伯克级)",90,3,370,100,2,1,"SLQ-32(V)6"),
    ("BS08","DDG-125起(阿利伯克级)",96,3,370,100,2,1,"SLQ-32(V)6"),
]

THREATS = [
    ("TH01","亚音速巡航导弹","巡航导弹",0.75,0.75,0.1,30,5,"复合制导","掠海突防"),
    ("TH02","超音速反舰导弹","超音速反舰导弹",2.8,3.0,0.3,10,12,"主动雷达末制导","掠海突防"),
    ("TH03","亚音速隐身反舰导弹","亚音速反舰导弹",0.9,0.9,0.05,3,10,"红外成像末制导","掠海突防"),
    ("TH04","亚音速反舰导弹","亚音速反舰导弹",0.85,0.85,0.3,5,8,"主动雷达末制导","掠海突防"),
    ("TH05","亚超结合反舰导弹","超音速反舰导弹",0.8,3.0,0.1,7,10,"主动雷达末制导","亚超结合"),
    ("TH06","高超音速反舰导弹","超音速反舰导弹",5.0,4.5,0.1,28000,8,"复合制导","高空俯冲"),
    ("TH07","反舰弹道导弹","弹道导弹",10,5.0,0.05,0,3,"雷达末制导","高空俯冲"),
    ("TH08","自杀式无人机","无人机",0.15,0.15,0.01,100,3,"卫星加惯性","直飞"),
    ("TH09","常规战斗机","战斗机",1.8,1.8,1.0,0,9,"不适用","蛇形机动"),
    ("TH10","隐身战斗机","战斗机",1.6,1.6,0.005,0,9,"不适用","蛇形机动"),
    ("TH11","Dong Feng-11","短程弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH12","M-11","短程弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH13","Dong Feng-11A","短程弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH14","Dong Feng-11AZT","短程弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH15","Dong Feng-15","短程弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH16","Dong Feng-16","弹道导弹",0.0,0.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH17","DF-12(M20)","弹道导弹",0.0,0.0,0.5,0,3,"惯导加卫星","机动飞行"),
    ("TH18","M20A","弹道导弹",0.0,0.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH19","Dong Feng-15(CSS-6)","弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH20","Ju Lang-2","弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","突防诱饵"),
    ("TH21","DF-41","弹道导弹",6.0,6.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH22","东风-21","弹道导弹",0.0,0.0,0.5,0,3,"惯导加卫星","弹道突防"),
    ("TH23","DF-17高超音速","高超音速导弹",0.0,0.0,0.3,0,8,"惯导加卫星","高超音速滑翔"),
    ("TH24","东风-26反舰弹道","反舰弹道导弹",0.0,0.0,0.1,0,5,"雷达末制导","弹道突防"),
    ("TH25","DF-21D反舰弹道","反舰弹道导弹",0.0,0.0,0.5,0,5,"雷达末制导","弹道突防"),
    ("TH26","DF-26B反舰弹道","反舰弹道导弹",0.0,0.0,0.5,0,5,"雷达末制导","弹道突防"),
]

EQUIPMENT = [
    ("AN/SPY-1","AN/SPY-1","多功能相控阵雷达","蓝方",450,10,"PESA 3D雷达"),
    ("SPY-1A","SPY-1A","多功能相控阵雷达","蓝方",400,0,"首次生产型号"),
    ("SPY-1B","SPY-1B","多功能相控阵雷达","蓝方",0,0,"VLSI技术"),
    ("SPY-1B(V)","SPY-1B(V)","多功能相控阵雷达","蓝方",0,0,"动目标指示"),
    ("SPY-1D","SPY-1D","多功能相控阵雷达","蓝方",0,0,"伯克级专用"),
    ("SPY-1D(V)","SPY-1D(V)","多功能相控阵雷达","蓝方",0,0,"近海升级"),
    ("SPY-1E/SPY-2","SPY-1E/SPY-2","多功能相控阵雷达","蓝方",0,0,"唯一AESA"),
    ("AN/SPY-4","AN/SPY-4","搜索雷达","蓝方",0,0,"体搜索"),
    ("AN/APG-77","AN/APG-77","多功能相控阵雷达","蓝方",510,0,"F-22配备"),
    ("AN/APG-81","AN/APG-81","火控雷达","蓝方",0,0,"F-35配备"),
    ("LRDR","LRDR","早期预警雷达","蓝方",0,0,"氮化镓AESA"),
    ("AN/SPY-7(V)1","AN/SPY-7(V)1","多功能相控阵雷达","蓝方",0,0,"宙斯盾BMD"),
    ("AN/SPY-6","AN/SPY-6","多功能相控阵雷达","蓝方",0,0,"伯克Flight III"),
    ("AN/SPY-7(V)2","AN/SPY-7(V)2","多功能相控阵雷达","蓝方",0,0,"西班牙F110"),
    ("AN/SPY-7(V)3","AN/SPY-7(V)3","多功能相控阵雷达","蓝方",0,0,"加拿大河流级"),
]



# ===== 蓝方进攻导弹（CSV蓝方数据）=====
BLUE_MISSILES = [
    ("BM01","Army Tactical Missile System (ATACMS)","弹道导弹","蓝方",0,0,0,"低空弹道",0,0.5,"惯导加卫星","",""),
    ("BM02","ATACMS Block 1A","弹道导弹","蓝方",0,0,300.0,"低空弹道",0,0.5,"惯导加卫星","",""),
    ("BM03","ATACMS Block 3","弹道导弹","蓝方",0,0,250.0,"低空弹道",0,0.5,"惯导加卫星","",""),
    ("BM04","Javelin","反坦克导弹","蓝方",0.41,0.41,2.5,"低空弹道",0,0.5,"主动雷达末制导","","高"),
    ("BM05","Joint Air-to-Surface Standoff Missile","巡航导弹","蓝方",0.8,0.8,370.0,"低空弹道",0,0.1,"主动雷达末制导","隐身","高"),
    ("BM06","Long Range Anti-Ship Missile","反舰巡航导弹","蓝方",0.8,0.8,320.0,"低空弹道",5,0.1,"主动雷达末制导","","高"),
    ("BM07","Harpoon","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","低空突防","中"),
    ("BM08","Standoff Land Attack Missile (SLAM)","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM09","Standoff Land Attack Missile - Extended Response","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM10","Harpoon Block II","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM11","Harpoon Block II+","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM12","Harpoon Block IA (Air-launched)","反舰巡航导弹","蓝方",0.8,0.8,120.0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM13","Harpoon Block IA (Surface/Sub-launched)","反舰巡航导弹","蓝方",0.8,0.8,92.6,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM14","Harpoon Block ID","反舰巡航导弹","蓝方",0.8,0.8,240.0,"低空弹道",5,0.1,"主动雷达末制导","低空突防","中"),
    ("BM15","Harpoon Block IG","反舰巡航导弹","蓝方",0.8,0.8,0,"低空弹道",5,0.1,"主动雷达末制导","","中"),
    ("BM16","标准增程主动导弹/标准-6","防空导弹/反舰导弹/弹道导弹防御导弹","蓝方",0,0,240.0,"低空弹道",5,0.1,"主动雷达末制导","","高"),
    ("BM17","标准-6 Block IB","高超音速导弹","蓝方",0,0,0,"低空弹道",0,0.3,"主动雷达末制导","高超音速","极高"),
    ("BM18","神枪手空对空导弹","空对空导弹","蓝方",0,0,0,"低空弹道",0,0.5,"主动雷达末制导","","高"),
    ("BM19","RIM-161","反舰弹道导弹","蓝方",3.68,3.68,0,"弹道",0,0.5,"主动雷达末制导","","高"),
    ("BM20","SM-3 Block IIA","反舰弹道导弹","蓝方",13.2,13.2,0,"弹道",0,0.5,"主动雷达末制导","","高"),
    ("BM21","SM-6","多用途舰载导弹","蓝方",3.5,3.5,460.0,"弹道",0,0.3,"主动雷达末制导","低空突防","极高"),
]

# ===== 武器总目录（CSV全量54条）=====
WEAPON_CATALOG = [
    ("DF-11","Dong Feng-11","短程弹道导弹","红方",6.0,600.0,0.5,"","中"),
    ("M-11","M-11","短程弹道导弹","红方",6.0,0,0.5,"","中"),
    ("DF-11A","Dong Feng-11A","短程弹道导弹","红方",6.0,600.0,0.5,"","中"),
    ("DF-11AZT","Dong Feng-11AZT","短程弹道导弹","红方",6.0,0,0.5,"","中"),
    ("DF-15","Dong Feng-15","短程弹道导弹","红方",6.0,0,0.5,"","中"),
    ("Ghaznavi","Ghaznavi","短程弹道导弹","",0,0,0.5,"","中"),
    ("R-17","Scud B","弹道导弹","",0,300.0,0.5,"","中"),
    ("DF-16","Dong Feng-16","弹道导弹","红方",0,0,0.5,"","中"),
    ("YJ-18","Yingji [Eagle Strike]-18","反舰巡航导弹","红方",3.0,540.0,0.1,"低空突防","高"),
    ("DF-12 / M20","DF-12 (M20 / CSS-X-15)","弹道导弹","红方",0,280.0,0.5,"机动飞行（末端前拉起机动）","中"),
    ("M20A","M20A","弹道导弹","红方",0,0,0.5,"","中"),
    ("M20B","M20B","反舰巡航导弹","红方",0,0,0.1,"","中"),
    ("DF-15_2","Dong Feng-15 (CSS-6)","弹道导弹","红方",6.0,600.0,0.5,"","中"),
    ("JL-2","Ju Lang-2","弹道导弹","红方",6.0,8000.0,0.5,"penetration aids and decoys","高"),
    ("DF-41","DF-41","弹道导弹","红方",6.0,0,0.5,"","高"),
    ("DF-17","DF-17","高超音速导弹","红方",0,0,0.3,"hypersonic glide vehicle","高"),
    ("HN-1A","Hong Niao-1A","巡航导弹","红方",0.8,600.0,0.1,"低空突防","中"),
    ("HN-1B","Hong Niao-1B","巡航导弹","红方",0.8,650.0,0.1,"低空突防","中"),
    ("HN-2A","Hong Niao-2A","巡航导弹","红方",0.8,1800.0,0.1,"","高"),
    ("HN-2B","Hong Niao-2B","巡航导弹","红方",0.8,1800.0,0.1,"","高"),
    ("HN-2C","Hong Niao-2C","巡航导弹","红方",0.8,1400.0,0.1,"","高"),
    ("HN-3A","Hong Niao-3A","巡航导弹","红方",0.8,3000.0,0.1,"","高"),
    ("HN-3B","Hong Niao-3B","巡航导弹","红方",0.8,2200.0,0.1,"","高"),
    ("YJ-12","YJ-12","反舰巡航导弹","红方",0.8,450.0,0.1,"","高"),
    ("HN-1","Hong Niao-1A","巡航导弹","红方",0.8,600.0,0.1,"低空突防","中"),
    ("HN-2","Hong Niao-2A","巡航导弹","红方",0.8,1800.0,0.1,"","高"),
    ("HN-3","Hong Niao-3A","巡航导弹","红方",0.8,3000.0,0.1,"","高"),
    ("YJ-12_2","YJ-12","反舰巡航导弹","红方",0.8,450.0,0.1,"","中"),
    ("MGM-140/-164/-168","Army Tactical Missile System (ATACMS)","弹道导弹","蓝方",0,0,0.5,"",""),
    ("Block 1A","ATACMS Block 1A","弹道导弹","蓝方",0,300.0,0.5,"",""),
    ("Block 3/TACMS-Penetrator","ATACMS Block 3","弹道导弹","蓝方",0,250.0,0.5,"",""),
    ("FGM-148","Javelin","反坦克导弹","蓝方",0.41,2.5,0.5,"","高"),
    ("AGM-158","Joint Air-to-Surface Standoff Missile","巡航导弹","蓝方",0.8,370.0,0.1,"隐身","高"),
    ("LRASM","Long Range Anti-Ship Missile","反舰巡航导弹","蓝方",0.8,320.0,0.1,"","高"),
    ("RGM-84/UGM-84/AGM-84","Harpoon","反舰巡航导弹","蓝方",0.8,0,0.1,"低空突防","中"),
    ("AGM-84E","Standoff Land Attack Missile (SLAM)","反舰巡航导弹","蓝方",0.8,0,0.1,"","中"),
    ("SLAM-ER","Standoff Land Attack Missile - Extended Response","反舰巡航导弹","蓝方",0.8,0,0.1,"","中"),
    ("Harpoon Block II","Harpoon Block II","反舰巡航导弹","蓝方",0.8,0,0.1,"","中"),
    ("Block II+","Harpoon Block II+","反舰巡航导弹","蓝方",0.8,0,0.1,"","中"),
    ("AGM-84A","Harpoon Block IA (Air-launched)","反舰巡航导弹","蓝方",0.8,120.0,0.1,"","中"),
    ("RGM/UGM-84A","Harpoon Block IA (Surface/Sub-launched)","反舰巡航导弹","蓝方",0.8,92.6,0.1,"","中"),
    ("RGM84-F","Harpoon Block ID","反舰巡航导弹","蓝方",0.8,240.0,0.1,"低空突防","中"),
    ("RGM/UGM-84G","Harpoon Block IG","反舰巡航导弹","蓝方",0.8,0,0.1,"","中"),
    ("长剑-100","长剑-100 (CJ-100/DF-100)","超音速巡航导弹","红方",1.0,4000.0,0.3,"全程超音速突防、临近空间飞行","高"),
    ("DF-21","东风-21型弹道导弹","弹道导弹","红方",0,2000.0,0.5,"","高"),
    ("DF-26","东风-26","反舰弹道导弹","红方",0,5000.0,0.1,"","极高"),
    ("RIM-174","标准增程主动导弹/标准-6","防空导弹/反舰导弹/弹道导弹防御导弹","蓝方",0,240.0,0.1,"","高"),
    ("SM-6 Block IB","标准-6 Block IB","高超音速导弹","蓝方",0,0,0.3,"高超音速","极高"),
    ("AIM-174B","神枪手空对空导弹","空对空导弹","蓝方",0,0,0.5,"","高"),
    ("DF-21D","DF-21D","反舰弹道导弹","红方",0,0,0.5,"","高"),
    ("DF-26B","DF-26B","反舰弹道导弹","红方",0,0,0.5,"","高"),
    ("SM-3","RIM-161","反舰弹道导弹","蓝方",3.68,0,0.5,"","高"),
    ("SM-3 Block IIA","SM-3 Block IIA","反舰弹道导弹","蓝方",13.2,0,0.5,"","高"),
    ("标准-6防空导弹","SM-6","多用途舰载导弹","蓝方",3.5,460.0,0.3,"低空突防","极高"),
]

CARRIES = [
    ("RP01","RM01",8,5),("RP02","RM03",6,8),
    ("RP03","RM01",16,3),("RP03","RM02",8,3),
    ("RP04","RM01",24,3),("RP04","RM02",16,3),
    ("RP05","RM01",12,5),
    ("RP06","RM02",6,10),("RP06","RM04",4,8),("RP06","RM07",6,10),
    ("RP07","RM04",4,5),("RP07","RM05",2,5),
    ("RP09","RM01",16,3),("RP09","RM02",8,3),
    ("RP10","RM01",16,3),("RP10","RM02",8,3),
    ("RP11","RM04",8,5),
    ("RP04","RM08",4,5),("RP04","RM10",4,5),
    ("RP03","RM14",16,3),("RP04","RM14",24,3),("RP05","RM14",12,5),
    ("RP04","RM15",4,5),
    ("RP05","RM19",12,10),
    ("RP04","RM21",4,5),
    ("RP06","RM22",6,10),("RP04","RM22",8,3),
    ("RP06","RM24",6,10),("RP04","RM24",8,3),
    ("RP06","RM27",6,10),("RP04","RM27",8,3),
    ("RP06","RM29",6,10),("RP07","RM29",2,5),
    ("RP06","RM34",6,10),
    ("RP04","RM35",2,10),("RP04","RM36",2,10),
    ("RP04","RM37",2,10),("RP04","RM38",2,10),
]

EQUIPS = [
    ("BS01","BW01",24),("BS01","BW02",32),("BS01","BW03",8),("BS01","BW04",32),("BS01","BW05",21),("BS01","BW06",1550),
    ("BS02","BW01",24),("BS02","BW02",32),("BS02","BW04",32),("BS02","BW05",21),("BS02","BW06",1550),
    ("BS03","BW01",30),("BS03","BW02",40),("BS03","BW03",12),("BS03","BW04",40),("BS03","BW05",21),("BS03","BW06",1550),
    ("BS04","BW01",30),("BS04","BW02",40),("BS04","BW03",12),("BS04","BW04",40),("BS04","BW05",21),("BS04","BW06",1550),
    ("BS05","BW01",24),("BS05","BW02",32),("BS05","BW04",32),("BS05","BW05",21),("BS05","BW06",1550),
    ("BS06","BW01",24),("BS06","BW02",32),("BS06","BW04",32),("BS06","BW05",21),("BS06","BW06",1550),
    ("BS07","BW01",24),("BS07","BW02",32),("BS07","BW04",32),("BS07","BW05",21),("BS07","BW06",1550),
    ("BS08","BW01",24),("BS08","BW02",32),("BS08","BW04",32),("BS08","BW05",21),("BS08","BW06",1550),
]

PK_DATA = [
    ("BW01","TH01",0.80),("BW01","TH02",0.55),("BW01","TH03",0.82),("BW01","TH04",0.82),
    ("BW01","TH05",0.55),("BW01","TH06",0.30),("BW01","TH07",0.15),("BW01","TH08",0.70),
    ("BW01","TH09",0.75),("BW01","TH10",0.60),
    ("BW02","TH01",0.85),("BW02","TH02",0.70),("BW02","TH03",0.85),("BW02","TH04",0.85),
    ("BW02","TH05",0.70),("BW02","TH06",0.40),("BW02","TH07",0.50),("BW02","TH08",0.75),
    ("BW02","TH09",0.80),("BW02","TH10",0.65),
    ("BW03","TH07",0.83),
    ("BW04","TH01",0.75),("BW04","TH02",0.45),("BW04","TH03",0.78),("BW04","TH04",0.78),
    ("BW04","TH05",0.45),("BW04","TH06",0.20),("BW04","TH08",0.65),
    ("BW04","TH09",0.70),("BW04","TH10",0.55),
    ("BW05","TH01",0.90),("BW05","TH02",0.60),("BW05","TH03",0.92),("BW05","TH04",0.92),
    ("BW05","TH05",0.60),("BW05","TH06",0.25),("BW05","TH08",0.80),
    ("BW06","TH01",0.50),("BW06","TH02",0.20),("BW06","TH03",0.55),("BW06","TH04",0.55),
    ("BW06","TH05",0.20),("BW06","TH08",0.60),
    ("BW01","TH11",0.15),("BW02","TH11",0.45),("BW03","TH11",0.80),("BW04","TH11",0.10),
    ("BW01","TH12",0.15),("BW02","TH12",0.45),("BW03","TH12",0.80),("BW04","TH12",0.10),
    ("BW01","TH13",0.15),("BW02","TH13",0.45),("BW03","TH13",0.80),("BW04","TH13",0.10),
    ("BW01","TH14",0.15),("BW02","TH14",0.45),("BW03","TH14",0.80),("BW04","TH14",0.10),
    ("BW01","TH15",0.15),("BW02","TH15",0.45),("BW03","TH15",0.80),("BW04","TH15",0.10),
    ("BW01","TH16",0.15),("BW02","TH16",0.45),("BW03","TH16",0.80),("BW04","TH16",0.10),
    ("BW01","TH17",0.15),("BW02","TH17",0.45),("BW03","TH17",0.80),("BW04","TH17",0.10),
    ("BW01","TH18",0.15),("BW02","TH18",0.45),("BW03","TH18",0.80),("BW04","TH18",0.10),
    ("BW01","TH19",0.15),("BW02","TH19",0.45),("BW03","TH19",0.80),("BW04","TH19",0.10),
    ("BW01","TH20",0.15),("BW02","TH20",0.45),("BW03","TH20",0.80),("BW04","TH20",0.10),
    ("BW01","TH21",0.15),("BW02","TH21",0.45),("BW03","TH21",0.80),("BW04","TH21",0.10),
    ("BW01","TH22",0.15),("BW02","TH22",0.45),("BW03","TH22",0.80),("BW04","TH22",0.10),
    ("BW01","TH23",0.25),("BW02","TH23",0.35),("BW04","TH23",0.15),
    ("BW01","TH24",0.15),("BW02","TH24",0.45),("BW03","TH24",0.80),("BW04","TH24",0.10),
    ("BW01","TH25",0.15),("BW02","TH25",0.45),("BW03","TH25",0.80),("BW04","TH25",0.10),
    ("BW01","TH26",0.15),("BW02","TH26",0.45),("BW03","TH26",0.80),("BW04","TH26",0.10),
]

# ===== 红方防空武器（红方拦截决策用）=====
RED_DEF_WEAPONS = [
    ("RW01","HHQ-9B远程防空导弹","防空导弹",200,15,4.0,0.82,0.55,0.40,0.85,0.70,0.50),
    ("RW02","HHQ-16中程防空导弹","防空导弹",70,5,3.0,0.72,0.42,0.30,0.78,0.60,0.40),
    ("RW03","红旗-10近程防空导弹","防空导弹",9,0.5,2.5,0.90,0.55,0.20,0.88,0.75,0.60),
    ("RW04","1130近防炮","近防炮",3,0.1,0,0.55,0.22,0.10,0.60,0.45,0.50),
]
# Pk列顺序: 亚音速,超音速,高超音速,掠海亚音速,掠海超音速,无人机

# 蓝方来袭武器
BLUE_INCOMING = [
    ("BI01","战斧巡航导弹",0.75,0.1,30,"亚音速"),
    ("BI02","鱼叉反舰导弹",0.85,0.3,5,"亚音速"),
    ("BI03","LRASM隐身反舰导弹",0.9,0.01,3,"亚音速隐身"),
    ("BI04","SM-6反舰模式",3.5,0.3,15,"超音速"),
    ("BI05","AGM-158C远程反舰导弹",0.9,0.05,5,"亚音速隐身"),
    ("BI06","F/A-18E战斗机",1.8,3.0,0,"战斗机"),
    ("BI07","F-35C隐身战斗机",1.6,0.005,0,"隐身战斗机"),
    ("BI08","MQ-25舰载无人机",0.6,0.5,50,"无人机"),
]

def find(lst,id_): return next((x for x in lst if x[0]==id_),None)

# ============================================================
# 红方防御Pk查询
# ============================================================
def get_def_pk(rw_id, bi_type):
    rw = find(RED_DEF_WEAPONS, rw_id)
    if not rw: return 0
    m = {"亚音速":6,"超音速":7,"高超音速":8,"掠海亚音速":9,"掠海超音速":10,"无人机":11,
         "亚音速隐身":6,"隐身战斗机":8,"战斗机":7}
    idx = m.get(bi_type, 6)
    return rw[idx] if idx < len(rw) else 0

# ============================================================
# 问答生成
# ============================================================
def gen_qa():
    Q, A = [], []
    qid = 0
    used = set()

    # ========== 第一大类：蓝方来袭 → 红方拦截决策 ==========

    # --- 1A：红方选择最优拦截武器 ---
    red_ships = [
        ("055型驱逐舰",["RW01","RW02","RW03","RW04"]),
        ("052D型驱逐舰",["RW01","RW02","RW03","RW04"]),
        ("054A型护卫舰",["RW02","RW03","RW04"]),
    ]
    for bi in BLUE_INCOMING:
        for rs_name, rs_weapons in red_ships:
            for dist in [5,15,30,50,80,120,180]:
                key = ("1A",bi[0],rs_name,dist)
                if key in used: continue
                # 筛选射程内武器
                candidates = []
                for rwid in rs_weapons:
                    rw = find(RED_DEF_WEAPONS, rwid)
                    if rw and rw[3] >= dist and rw[4] <= dist:
                        pk = get_def_pk(rwid, bi[5])
                        candidates.append((rwid, rw[1], pk, rw[3]))
                if not candidates: continue
                used.add(key)
                candidates.sort(key=lambda x:x[2], reverse=True)
                best = candidates[0]
                pk2 = round(1-(1-best[2])**2, 4)
                qid += 1
                cand_str = "、".join([f"{c[1]}(Pk={c[2]},射程{c[3]}km)" for c in candidates])
                Q.append({"id":f"Q{qid:03d}","scenario":"红方拦截_选择武器",
                    "question":f"蓝方{bi[1]}（{bi[0]}，马赫{bi[2]}）从{dist}km处逼近红方{rs_name}。红方应选择哪款武器拦截？",
                    "db_type":random.choice(["RDB","GDB"])})
                A.append({"id":f"Q{qid:03d}","可用武器":cand_str,"最优武器":best[1],
                    "单发Pk":best[2],"双发Pk":pk2,
                    "计算过程":f"射程≥{dist}km的武器中Pk最高的是{best[1]}(Pk={best[2]})，双发Pk=1-(1-{best[2]})²={pk2}",
                    "决策":f"选择{best[1]}拦截"})
                if qid >= 40: break
            if qid >= 40: break
        if qid >= 40: break

    # --- 1B：红方多威胁优先级排序 ---
    threat_batches = [
        [("BI01",4,120),("BI04",2,80),("BI06",2,200)],
        [("BI02",6,50),("BI03",2,60),("BI08",4,30)],
        [("BI04",3,100),("BI01",8,150),("BI07",2,250)],
        [("BI03",4,80),("BI02",4,45),("BI04",2,110)],
        [("BI01",6,100),("BI06",4,180),("BI03",2,70)],
        [("BI05",3,90),("BI04",2,60),("BI08",6,25)],
        [("BI02",8,55),("BI07",2,220),("BI01",4,130)],
        [("BI04",4,95),("BI03",3,75),("BI06",2,160)],
    ]
    for rs_name in ["055型驱逐舰","052D型驱逐舰"]:
        for batches in threat_batches:
            qid += 1
            arrivals = []
            batch_strs = []
            for bi_id, qty, dist in batches:
                bi = find(BLUE_INCOMING, bi_id)
                t_arr = round(dist*1000/(bi[2]*MACH), 1)
                arrivals.append((bi[1], qty, dist, bi[2], t_arr))
                batch_strs.append(f"{bi[1]}×{qty}枚(马赫{bi[2]},距离{dist}km)")
            arrivals.sort(key=lambda x: x[4])
            q_text = f"红方{rs_name}同时探测到{len(batches)}批来袭目标：{'；'.join(batch_strs)}。红方应按什么顺序拦截？"
            priority = [f"{a[0]}({a[4]}秒)" for a in arrivals]
            calc = "；".join([f"{a[0]}:{a[2]}km÷(马赫{a[3]}×340)={a[4]}秒" for a in arrivals])
            Q.append({"id":f"Q{qid:03d}","scenario":"红方拦截_优先级排序",
                "question":q_text,"db_type":random.choice(["RDB","GDB"])})
            A.append({"id":f"Q{qid:03d}","优先级顺序":priority,
                "计算过程":calc,
                "决策":f"按到达时间排序：{'→'.join([a[0] for a in arrivals])}"})

    # --- 1C：红方弹药分配决策 ---
    ammo_scenarios = [
        ("055型驱逐舰",[("RW01",32),("RW02",48),("RW03",24),("RW04",1550)],
         [("BI04","超音速",4),("BI01","亚音速",8)]),
        ("055型驱逐舰",[("RW01",32),("RW02",48),("RW03",24),("RW04",1550)],
         [("BI03","亚音速隐身",6),("BI02","亚音速",6)]),
        ("052D型驱逐舰",[("RW01",16),("RW02",32),("RW03",16),("RW04",1550)],
         [("BI04","超音速",3),("BI01","亚音速",6),("BI08","无人机",4)]),
        ("054A型护卫舰",[("RW02",32),("RW03",16),("RW04",1550)],
         [("BI02","亚音速",4),("BI03","亚音速隐身",4)]),
        ("055型驱逐舰",[("RW01",32),("RW02",48),("RW03",24),("RW04",1550)],
         [("BI04","超音速",6),("BI03","亚音速隐身",4),("BI08","无人机",8)]),
        ("052D型驱逐舰",[("RW01",16),("RW02",32),("RW03",16),("RW04",1550)],
         [("BI01","亚音速",10),("BI04","超音速",4)]),
        ("054A型护卫舰",[("RW02",32),("RW03",16),("RW04",1550)],
         [("BI05","亚音速隐身",3),("BI06","战斗机",2)]),
        ("055型驱逐舰",[("RW01",32),("RW02",48),("RW03",24),("RW04",1550)],
         [("BI07","隐身战斗机",2),("BI04","超音速",4),("BI01","亚音速",6)]),
    ]
    for rs_name, ammo_list, threat_list in ammo_scenarios:
        qid += 1
        ammo_str = "、".join([f"{find(RED_DEF_WEAPONS,a[0])[1]}×{a[1]}枚" for a in ammo_list if find(RED_DEF_WEAPONS,a[0])])
        total_incoming = sum(t[2] for t in threat_list)
        threat_str = "、".join([f"{find(BLUE_INCOMING,t[0])[1]}×{t[2]}枚" for t in threat_list])
        # 为每种威胁找最优武器
        assignments = []
        total_used = 0
        for bi_id, bi_type, qty in threat_list:
            bi = find(BLUE_INCOMING, bi_id)
            best_rw, best_pk = None, 0
            for rwid, stock in ammo_list:
                rw = find(RED_DEF_WEAPONS, rwid)
                if not rw: continue
                pk = get_def_pk(rwid, bi_type)
                if pk > best_pk:
                    best_pk = pk
                    best_rw = rw
            if best_rw:
                used_qty = qty * 2
                pk2 = round(1-(1-best_pk)**2, 4)
                expect_kill = round(qty * pk2, 2)
                expect_leak = round(qty - expect_kill, 2)
                assignments.append(f"{bi[1]}×{qty}枚→用{best_rw[1]}(Pk={best_pk},双发Pk={pk2})，消耗{used_qty}枚，预期拦截{expect_kill}枚，突防{expect_leak}枚")
                total_used += used_qty
        total_ammo = sum(a[1] for a in ammo_list if find(RED_DEF_WEAPONS,a[0]) and find(RED_DEF_WEAPONS,a[0])[3]>5)
        enough = "够用" if total_ammo >= total_used else "不够"
        Q.append({"id":f"Q{qid:03d}","scenario":"红方拦截_弹药分配",
            "question":f"红方{rs_name}（弹药：{ammo_str}）面对来袭{total_incoming}枚导弹（{threat_str}）。采用射-射流程每目标2枚，如何分配武器？弹药够不够？",
            "db_type":"RDB"})
        A.append({"id":f"Q{qid:03d}","分配方案":assignments,"弹药消耗":total_used,"弹药是否充足":enough,
            "决策":f"总消耗{total_used}枚，{'弹药充足' if enough=='够用' else '弹药不足需增援'}"})

    # --- 1D：红方防空层级递进 ---
    layer_scenarios = [
        ("055型",12,"BI04","超音速",[("RW01",0.55),("RW03",0.55),("RW04",0.22)]),
        ("055型",8,"BI02","亚音速",[("RW01",0.82),("RW02",0.72),("RW03",0.90),("RW04",0.55)]),
        ("052D型",15,"BI01","亚音速",[("RW01",0.82),("RW02",0.72),("RW03",0.90),("RW04",0.55)]),
        ("052D型",10,"BI03","亚音速隐身",[("RW01",0.82),("RW02",0.72),("RW03",0.90),("RW04",0.55)]),
        ("054A型",6,"BI02","亚音速",[("RW02",0.72),("RW03",0.90),("RW04",0.55)]),
        ("055型",20,"BI04","超音速",[("RW01",0.55),("RW02",0.42),("RW03",0.55),("RW04",0.22)]),
        ("052D型",5,"BI04","超音速",[("RW02",0.42),("RW03",0.55),("RW04",0.22)]),
        ("055型",18,"BI03","亚音速隐身",[("RW01",0.82),("RW02",0.72),("RW03",0.90),("RW04",0.55)]),
    ]
    for rs_name, dist, bi_id, bi_type, layers in layer_scenarios:
        bi = find(BLUE_INCOMING, bi_id)
        qid += 1
        # 筛选射程内的层
        active = []
        for rwid, pk in layers:
            rw = find(RED_DEF_WEAPONS, rwid)
            if rw and rw[3] >= dist:
                active.append((rw[1], pk, rw[3]))
        if not active:
            active = [(find(RED_DEF_WEAPONS,layers[-1][0])[1], layers[-1][1], find(RED_DEF_WEAPONS,layers[-1][0])[3])]
        leak = 1.0
        for _, pk, _ in active:
            leak *= (1 - pk)
        leak = round(leak, 4)
        total_pk = round(1 - leak, 4)
        layer_str = "→".join([f"{a[0]}(Pk={a[1]})" for a in active])
        calc = "×".join([f"(1-{a[1]})" for a in active]) + f"={leak}"
        Q.append({"id":f"Q{qid:03d}","scenario":"红方拦截_层级递进",
            "question":f"蓝方1枚{bi[1]}（马赫{bi[2]}）距红方{rs_name}驱逐舰{dist}km。红方可用防御层次及拦截概率为{layer_str}。逐层拦截的综合拦截率是多少？",
            "db_type":"RDB"})
        A.append({"id":f"Q{qid:03d}","防御层次":layer_str,"突防概率":leak,"综合拦截率":total_pk,
            "计算过程":f"突防概率={calc}，综合拦截率=1-{leak}={total_pk}",
            "决策":f"综合拦截率{total_pk*100}%，{'防御充分' if total_pk>0.9 else '需加强防御'}"})

    # ========== 第二大类：红方主动打击蓝方 ==========

    # --- 2A：红方选择最优打击方案 ---
    strike_missiles = [m for m in RED_MISSILES if m[3]>0 and m[5]>0]
    for tgt in BLUE_TARGETS:
        for dist in [200,300,400,500,800]:
            key = ("2A",tgt[0],dist)
            if key in used: continue
            # 查哪些平台+导弹组合能打到
            options = []
            for c in CARRIES:
                m = find(RED_MISSILES, c[1])
                p = find(RED_PLATFORMS, c[0])
                if m and p and m[5]>=dist and m[3]>0:
                    options.append((p[1],p[0],m[1],m[0],m[4],m[5],c[2]))
            if len(options)<2: continue
            used.add(key)
            options.sort(key=lambda x:x[4], reverse=True)
            best = options[0]
            qid += 1
            opt_str = "；".join([f"{o[0]}发射{o[2]}(末段马赫{o[4]},射程{o[5]}km,可搭载{o[6]}枚)" for o in options[:4]])
            Q.append({"id":f"Q{qid:03d}","scenario":"红方打击_选择方案",
                "question":f"红方需打击{dist}km外的蓝方{tgt[1]}（{tgt[0]}）。可用方案有多个，应选哪个平台+导弹组合？（突防速度优先）",
                "db_type":"GDB"})
            A.append({"id":f"Q{qid:03d}","可用方案":opt_str,"最优平台":best[0],"最优导弹":best[2],
                "末段速度":best[4],"可搭载数":best[6],
                "计算过程":f"射程≥{dist}km的组合中末段速度最高的是{best[2]}(马赫{best[4]})",
                "决策":f"选择{best[0]}发射{best[2]}，末段马赫{best[4]}突防"})
            if len([k for k in used if k[0]=="2A"]) >= 20: break
        if len([k for k in used if k[0]=="2A"]) >= 20: break

    # --- 2B：红方多平台协同分配 ---
    collab_scenarios = [
        ([("BT01",500),("BT02",300)],[("RP04",["RM01","RM02"]),("RP06",["RM02","RM07"])]),
        ([("BT01",600),("BT03",400)],[("RP04",["RM01","RM02"]),("RP03",["RM01","RM02"])]),
        ([("BT02",250),("BT04",350)],[("RP03",["RM01","RM02"]),("RP07",["RM04","RM05"])]),
        ([("BT01",500),("BT02",300),("BT05",200)],[("RP04",["RM01","RM02"]),("RP06",["RM02","RM04","RM07"]),("RP03",["RM01","RM02"])]),
        ([("BT03",400),("BT04",250)],[("RP04",["RM01","RM02"]),("RP11",["RM04"])]),
        ([("BT01",800),("BT02",500)],[("RP04",["RM01","RM02"]),("RP06",["RM07","RM34"])]),
        ([("BT06",600),("BT03",350)],[("RP04",["RM01","RM02"]),("RP05",["RM01"])]),
        ([("BT02",300),("BT05",150)],[("RP03",["RM01","RM02"]),("RP11",["RM04"])]),
    ]
    for targets, platforms in collab_scenarios:
        qid += 1
        tgt_str = "、".join([f"{find(BLUE_TARGETS,t[0])[1]}(距{t[1]}km)" for t in targets])
        plat_strs = []
        for pid, mids in platforms:
            p = find(RED_PLATFORMS, pid)
            m_detail = []
            for mid in mids:
                m = find(RED_MISSILES, mid)
                c = next((x for x in CARRIES if x[0]==pid and x[1]==mid), None)
                if m and c: m_detail.append(f"{m[1]}×{c[2]}枚(射程{m[5]}km)")
            plat_strs.append(f"{p[1]}({pid})搭载{'、'.join(m_detail)}")
        # 计算分配
        assign = []
        for tid, tdist in targets:
            tgt = find(BLUE_TARGETS, tid)
            best_p, best_m, best_qty = None, None, 0
            for pid, mids in platforms:
                p = find(RED_PLATFORMS, pid)
                for mid in mids:
                    m = find(RED_MISSILES, mid)
                    c = next((x for x in CARRIES if x[0]==pid and x[1]==mid), None)
                    if m and c and m[5] >= tdist:
                        if c[2] > best_qty:
                            best_p, best_m, best_qty = p[1], m[1], c[2]
            assign.append(f"{tgt[1]}(距{tdist}km)←{best_p}发射{best_m}×{best_qty}枚" if best_p else f"{tgt[1]}无可用方案")
        Q.append({"id":f"Q{qid:03d}","scenario":"红方打击_协同分配",
            "question":f"红方需同时打击{len(targets)}个蓝方目标：{tgt_str}。可用平台：{'；'.join(plat_strs)}。如何分配？",
            "db_type":"GDB"})
        A.append({"id":f"Q{qid:03d}","分配方案":assign,
            "计算过程":"对每个目标筛选射程满足的平台+导弹组合，选火力最大的分配",
            "决策":"；".join(assign)})

    # --- 2C：红方发射时间同步 ---
    sync_scenarios = [
        ("RP01","RM01",0.8,400,"RP04","RM02",3.0,250),
        ("RP06","RM07",0.8,500,"RP04","RM01",0.8,300),
        ("RP01","RM01",0.8,350,"RP06","RM02",3.0,200),
        ("RP03","RM01",0.8,300,"RP04","RM02",3.0,250),
        ("RP06","RM07",0.8,600,"RP03","RM01",0.8,400),
        ("RP04","RM01",0.8,500,"RP07","RM04",0.9,150),
        ("RP01","RM01",0.8,450,"RP04","RM02",3.0,300),
        ("RP06","RM02",3.0,350,"RP04","RM01",0.8,500),
        ("RP03","RM02",3.0,200,"RP06","RM07",0.8,800),
        ("RP05","RM01",0.8,300,"RP04","RM02",3.0,280),
    ]
    for p1id,m1id,s1,d1,p2id,m2id,s2,d2 in sync_scenarios:
        p1,p2 = find(RED_PLATFORMS,p1id), find(RED_PLATFORMS,p2id)
        m1,m2 = find(RED_MISSILES,m1id), find(RED_MISSILES,m2id)
        if not all([p1,p2,m1,m2]): continue
        t1 = round(d1*1000/(s1*MACH), 1)
        t2 = round(d2*1000/(s2*MACH), 1)
        delay = round(abs(t1-t2), 1)
        if t1 > t2:
            first, second = f"{p1[1]}({m1[1]})", f"{p2[1]}({m2[1]})"
        else:
            first, second = f"{p2[1]}({m2[1]})", f"{p1[1]}({m1[1]})"
        qid += 1
        Q.append({"id":f"Q{qid:03d}","scenario":"红方打击_时间同步",
            "question":f"红方计划两轴同时打击目标：{p1[1]}从{d1}km发射{m1[1]}(马赫{s1})，{p2[1]}从{d2}km发射{m2[1]}(马赫{s2})。后发平台应延迟多少秒？",
            "db_type":"RDB"})
        A.append({"id":f"Q{qid:03d}","轴1飞行时间_秒":t1,"轴2飞行时间_秒":t2,"延迟_秒":delay,
            "计算过程":f"轴1:{d1}km÷(马赫{s1}×340)={t1}秒；轴2:{d2}km÷(马赫{s2}×340)={t2}秒；延迟={delay}秒",
            "决策":f"{first}先发射，{second}延迟{delay}秒(≈{round(delay/60,1)}分钟)后发射"})

    # --- 2D：红方火力充足性判断 ---
    fleet_scenarios = [
        ("单艘伯克级",[("BT02",12)]),
        ("2艘伯克级+1艘巡洋舰",[("BT02",12),("BT02",12),("BT03",16)]),
        ("航母编队(航母+2驱+1巡)",[("BT01",50),("BT02",12),("BT02",12),("BT03",16)]),
        ("单艘护卫舰",[("BT04",8)]),
        ("补给舰+1驱",[("BT05",6),("BT02",12)]),
        ("2艘伯克级",[("BT02",12),("BT02",12)]),
        ("巡洋舰+护卫舰",[("BT03",16),("BT04",8)]),
        ("航母+1驱",[("BT01",50),("BT02",12)]),
    ]
    for fleet_name, targets in fleet_scenarios:
        for pid in ["RP04","RP03"]:
            p = find(RED_PLATFORMS, pid)
            if not p: continue
            carries_for_p = [c for c in CARRIES if c[0]==pid and find(RED_MISSILES,c[1]) and find(RED_MISSILES,c[1])[5]>0]
            if not carries_for_p: continue
            total_avail = sum(c[2] for c in carries_for_p)
            total_need = sum(t[1] for t in targets)
            diff = total_avail - total_need
            qid += 1
            tgt_str = "+".join([f"{find(BLUE_TARGETS,t[0])[1]}({t[1]}枚)" for t in targets])
            avail_str = "、".join([f"{find(RED_MISSILES,c[1])[1]}×{c[2]}枚" for c in carries_for_p[:5]])
            Q.append({"id":f"Q{qid:03d}","scenario":"红方打击_火力充足性",
                "question":f"红方1艘{p[1]}（{pid}，可搭载{avail_str}，合计{total_avail}枚）计划打击蓝方{fleet_name}（需{tgt_str}，合计{total_need}枚）。弹药够不够？差多少？",
                "db_type":"RDB"})
            A.append({"id":f"Q{qid:03d}","可用弹药":total_avail,"所需弹药":total_need,"差值":diff,
                "计算过程":f"可用{total_avail}枚-所需{total_need}枚=差值{diff}枚",
                "决策":f"{'弹药充足(富余'+str(diff)+'枚)' if diff>0 else '弹药刚好够' if diff==0 else '弹药不足(差'+str(abs(diff))+'枚)，需增派平台'}"})

    return Q, A

# ============================================================
# MySQL / Neo4j / 向量文档生成（与之前相同）
# ============================================================
def esc(s): return str(s).replace("'","''")
def gen_mysql():
    L = ["USE mdqa;\n","-- 红方导弹参数"]
    for m in RED_MISSILES: L.append(f"INSERT INTO red_missile VALUES ('{esc(m[0])}','{esc(m[1])}','{esc(m[2])}',{m[3]},{m[4]},{m[5]},'{esc(m[6])}',{m[7]},{m[8]},'{esc(m[9])}','{esc(m[10])}');")
    L.append("\n-- 红方平台参数")
    for p in RED_PLATFORMS: L.append(f"INSERT INTO red_platform VALUES ('{esc(p[0])}','{esc(p[1])}','{esc(p[2])}',{p[3]},{p[4]},'{esc(p[5])}');")
    L.append("\n-- 蓝方目标参数")
    for t in BLUE_TARGETS: L.append(f"INSERT INTO blue_target VALUES ('{esc(t[0])}','{esc(t[1])}','{esc(t[2])}',{t[3]},{t[4]},{t[5]},{t[6]});")
    L.append("\n-- 蓝方武器参数")
    for w in BLUE_WEAPONS: L.append(f"INSERT INTO blue_weapon VALUES ('{esc(w[0])}','{esc(w[1])}','{esc(w[2])}',{w[3]},{w[4]},{w[5]},{w[6]},{w[7]},{w[8]},{w[9]},'{esc(w[10])}',{w[11]});")
    L.append("\n-- 蓝方舰船参数")
    for s in BLUE_SHIPS: L.append(f"INSERT INTO blue_ship VALUES ('{esc(s[0])}','{esc(s[1])}',{s[2]},{s[3]},{s[4]},{s[5]},{s[6]},{s[7]},'{esc(s[8])}');")
    L.append("\n-- 来袭威胁参数")
    for t in THREATS: L.append(f"INSERT INTO threat_spec VALUES ('{esc(t[0])}','{esc(t[1])}','{esc(t[2])}',{t[3]},{t[4]},{t[5]},{t[6]},{t[7]},'{esc(t[8])}','{esc(t[9])}');")
    L.append("\n-- 雷达/装备参数")
    for e in EQUIPMENT: L.append(f"INSERT INTO equipment VALUES ('{esc(e[0])}','{esc(e[1])}','{esc(e[2])}','{esc(e[3])}',{e[4]},{e[5]},'{esc(e[6])}');")
    L.append("\n-- 蓝方进攻导弹参数")
    for bm in BLUE_MISSILES: L.append(f"INSERT INTO blue_missile VALUES ('{esc(bm[0])}','{esc(bm[1])}','{esc(bm[2])}','{esc(bm[3])}',{bm[4]},{bm[5]},{bm[6]},'{esc(bm[7])}',{bm[8]},{bm[9]},'{esc(bm[10])}','{esc(bm[11])}','{esc(bm[12])}');")
    L.append("\n-- 武器总目录")
    for wc in WEAPON_CATALOG: L.append(f"INSERT INTO weapon_catalog VALUES ('{esc(wc[0])}','{esc(wc[1])}','{esc(wc[2])}','{esc(wc[3])}',{wc[4]},{wc[5]},{wc[6]},'{esc(wc[7])}','{esc(wc[8])}');")
    return "\n".join(L)

def gen_neo4j():
    L = ["// MDQA v3.1 Neo4j\n","// ===== 节点 ====="]
    for p in RED_PLATFORMS: L.append(f"CREATE (:Platform {{id:'{esc(p[0])}',name:'{esc(p[1])}',type:'{esc(p[2])}'}});")
    for m in RED_MISSILES: L.append(f"CREATE (:Missile {{id:'{esc(m[0])}',name:'{esc(m[1])}',category:'{esc(m[2])}'}});")
    for t in BLUE_TARGETS: L.append(f"CREATE (:BlueTarget {{id:'{esc(t[0])}',name:'{esc(t[1])}',type:'{esc(t[2])}'}});")
    for w in BLUE_WEAPONS: L.append(f"CREATE (:Weapon {{id:'{esc(w[0])}',name:'{esc(w[1])}',category:'{esc(w[2])}'}});")
    for s in BLUE_SHIPS: L.append(f"CREATE (:Ship {{id:'{esc(s[0])}',name:'{esc(s[1])}'}});")
    for t in THREATS: L.append(f"CREATE (:ThreatType {{id:'{esc(t[0])}',name:'{esc(t[1])}',category:'{esc(t[2])}'}});")
    for e in EQUIPMENT: L.append(f"CREATE (:Equipment {{id:'{esc(e[0])}',name:'{esc(e[1])}',category:'{esc(e[2])}',faction:'{esc(e[3])}'}});")
    L.append("\n// ===== 搭载 =====")
    for c in CARRIES: L.append(f"MATCH (p:Platform {{id:'{esc(c[0])}'}}),(m:Missile {{id:'{esc(c[1])}'}}) CREATE (p)-[:搭载 {{最大搭载量:{c[2]},发射间隔_秒:{c[3]}}}]->(m);")
    L.append("\n// ===== 协同 =====")
    for a,b,w in [("RP03","RP04","舰艇编队"),("RP06","RP07","空中编队"),("RP01","RP06","岸空协同"),("RP03","RP06","海空协同"),("RP05","RP03","潜舰协同"),("RP09","RP03","舰艇编队"),("RP10","RP09","舰艇编队"),("RP11","RP03","舰艇护航")]:
        L.append(f"MATCH (a:Platform {{id:'{a}'}}),(b:Platform {{id:'{b}'}}) CREATE (a)-[:协同 {{方式:'{w}'}}]->(b);")
    L.append("\n// ===== 装备 =====")
    for e in EQUIPS: L.append(f"MATCH (s:Ship {{id:'{esc(e[0])}'}}),(w:Weapon {{id:'{esc(e[1])}'}}) CREATE (s)-[:装备 {{装载数量:{e[2]}}}]->(w);")
    L.append("\n// ===== 可拦截 =====")
    for pk in PK_DATA: L.append(f"MATCH (w:Weapon {{id:'{esc(pk[0])}'}}),(t:ThreatType {{id:'{esc(pk[1])}'}}) CREATE (w)-[:可拦截 {{基线概率:{pk[2]}}}]->(t);")
    L.append("\n// ===== 配备雷达 =====")
    for bs in BLUE_SHIPS:
        if '伯克' in bs[1]: L.append(f"MATCH (s:Ship {{id:'{esc(bs[0])}'}}),(e:Equipment {{id:'SPY-1D(V)'}}) CREATE (s)-[:配备雷达 {{型号:'SPY-1D(V)'}}]->(e);")
        elif '提康德罗加' in bs[1]: L.append(f"MATCH (s:Ship {{id:'{esc(bs[0])}'}}),(e:Equipment {{id:'SPY-1B'}}) CREATE (s)-[:配备雷达 {{型号:'SPY-1B'}}]->(e);")

    # ===== 红方防御侧 =====
    L.append("\n// ===== 红方防空武器节点 =====")
    for rw in RED_DEF_WEAPONS:
        L.append(f"CREATE (:RedWeapon {{id:'{esc(rw[0])}',name:'{esc(rw[1])}',category:'{esc(rw[2])}',max_range_km:{rw[3]},min_range_km:{rw[4]}}});")

    L.append("\n// ===== 蓝方来袭武器节点 =====")
    for bi in BLUE_INCOMING:
        L.append(f"CREATE (:BlueThreat {{id:'{esc(bi[0])}',name:'{esc(bi[1])}',speed_mach:{bi[2]},rcs:{bi[3]},type:'{esc(bi[5])}'}});")

    L.append("\n// ===== 蓝方进攻导弹节点 =====")
    for bm in BLUE_MISSILES:
        L.append(f"CREATE (:BlueMissile {{id:'{esc(bm[0])}',name:'{esc(bm[1])}',category:'{esc(bm[2])}',speed_mach:{bm[4]},range_km:{bm[6]}}});")

    L.append("\n// ===== 红方平台装备防空武器 =====")
    red_ship_weapons = [
        ("RP04","055型万吨驱逐舰",[("RW01",32),("RW02",48),("RW03",24),("RW04",1550)]),
        ("RP03","052D型导弹驱逐舰",[("RW01",16),("RW02",32),("RW03",16),("RW04",1550)]),
        ("RP09","052D型(旅洋III级)",[("RW01",16),("RW02",32),("RW03",16),("RW04",1550)]),
        ("RP10","052DL型驱逐舰",[("RW01",16),("RW02",32),("RW03",16),("RW04",1550)]),
        ("RP11","054A型护卫舰",[("RW02",32),("RW03",16),("RW04",1550)]),
    ]
    for pid, pname, weapons in red_ship_weapons:
        for rwid, qty in weapons:
            L.append(f"MATCH (p:Platform {{id:'{pid}'}}),(w:RedWeapon {{id:'{rwid}'}}) CREATE (p)-[:装备防空 {{装载数量:{qty}}}]->(w);")

    L.append("\n// ===== 红方防空武器可拦截蓝方来袭 =====")
    red_pk_map = [
        ("RW01","BI01",0.82),("RW01","BI02",0.82),("RW01","BI03",0.82),("RW01","BI04",0.55),("RW01","BI05",0.82),
        ("RW01","BI06",0.55),("RW01","BI07",0.40),("RW01","BI08",0.50),
        ("RW02","BI01",0.72),("RW02","BI02",0.72),("RW02","BI03",0.72),("RW02","BI04",0.42),("RW02","BI05",0.72),
        ("RW02","BI06",0.42),("RW02","BI07",0.30),("RW02","BI08",0.40),
        ("RW03","BI01",0.90),("RW03","BI02",0.90),("RW03","BI03",0.90),("RW03","BI04",0.55),("RW03","BI05",0.90),
        ("RW03","BI06",0.75),("RW03","BI07",0.20),("RW03","BI08",0.60),
        ("RW04","BI01",0.55),("RW04","BI02",0.55),("RW04","BI03",0.55),("RW04","BI04",0.22),("RW04","BI05",0.55),
        ("RW04","BI06",0.45),("RW04","BI07",0.10),("RW04","BI08",0.50),
    ]
    for rwid, biid, pk in red_pk_map:
        L.append(f"MATCH (w:RedWeapon {{id:'{rwid}'}}),(t:BlueThreat {{id:'{biid}'}}) CREATE (w)-[:可拦截 {{基线概率:{pk}}}]->(t);")

    L.append("\n// ===== 蓝方舰船搭载蓝方导弹 =====")
    blue_ship_missiles = [
        ("BS01",[("BM06",8),("BM12",32),("BM16",8)]),
        ("BS02",[("BM06",8),("BM12",32)]),
        ("BS03",[("BM06",8),("BM12",40),("BM16",12)]),
        ("BS04",[("BM06",8),("BM12",40),("BM16",12)]),
        ("BS05",[("BM06",8),("BM12",32)]),
        ("BS06",[("BM06",8),("BM12",32)]),
        ("BS07",[("BM06",8),("BM12",32)]),
        ("BS08",[("BM06",8),("BM12",32)]),
    ]
    for sid, missiles in blue_ship_missiles:
        for bmid, qty in missiles:
            L.append(f"MATCH (s:Ship {{id:'{sid}'}}),(m:BlueMissile {{id:'{bmid}'}}) CREATE (s)-[:搭载 {{装载数量:{qty}}}]->(m);")

    L.append("\n// ===== 蓝方舰船护卫蓝方目标 =====")
    L.append("MATCH (s:Ship {id:'BS01'}),(t:BlueTarget {id:'BT01'}) CREATE (s)-[:护卫 {角色:'编队防空'}]->(t);")
    L.append("MATCH (s:Ship {id:'BS02'}),(t:BlueTarget {id:'BT01'}) CREATE (s)-[:护卫 {角色:'编队防空'}]->(t);")
    L.append("MATCH (s:Ship {id:'BS03'}),(t:BlueTarget {id:'BT01'}) CREATE (s)-[:护卫 {角色:'防空指挥'}]->(t);")

    return "\n".join(L)

if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(BASE, "vector_db"))
    from documents import DOCUMENTS
    print("生成MySQL..."); open(os.path.join(OUT,"mysql_data.sql"),"w",encoding="utf-8").write(gen_mysql())
    print("生成Neo4j..."); open(os.path.join(OUT,"neo4j_data.cypher"),"w",encoding="utf-8").write(gen_neo4j())
    print("生成向量文档..."); json.dump(DOCUMENTS, open(os.path.join(OUT,"vector_documents.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    print("生成问答...")
    qs, ans = gen_qa()
    json.dump(qs, open(os.path.join(OUT,"questions.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(ans, open(os.path.join(OUT,"answers.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    from collections import Counter
    sc = Counter(q["scenario"] for q in qs)
    stats = {**dict(sc),"总计":len(qs)}
    json.dump(stats, open(os.path.join(OUT,"stats.json"),"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n完成！{len(qs)}个决策题：")
    for s,c in sc.most_common(): print(f"  {s}: {c}")
