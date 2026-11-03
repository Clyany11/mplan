-- 切换数据库
USE mdqa;

INSERT INTO equipment_catalog (equip_id, name, faction, category, max_range_km, core_specs) VALUES
-- ==========================================
-- 1. 蓝方导弹 (Blue Missiles)
-- ==========================================
('BM01', 'Army Tactical Missile System (ATACMS)', '蓝方', '战术弹道导弹', 165.0, '{"speed_mach": 3.0, "rcs": 0.5, "trajectory": "高抛弹道", "guidance": "惯导"}'),
('BM02', 'ATACMS Block 1A', '蓝方', '战术弹道导弹', 300.0, '{"speed_mach": 3.0, "rcs": 0.5, "trajectory": "高抛弹道", "guidance": "GPS/INS惯性导航"}'),
('BM03', 'ATACMS Block 3', '蓝方', '战术弹道导弹', 140.0, '{"speed_mach": 3.0, "rcs": 0.5, "trajectory": "高抛弹道", "guidance": "GPS/INS惯性导航"}'),
('BM04', 'Javelin', '蓝方', '反坦克导弹', 4.0, '{"speed_mach": 0.41, "rcs": 0.5, "trajectory": "攻顶/直瞄", "guidance": "红外成像被动寻的", "target_domain": "地面"}'),
('BM05', 'Joint Air-to-Surface Standoff Missile', '蓝方', '巡航导弹', 370.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空巡航/隐身突防", "guidance": "惯导+GPS+红外成像末制导", "penetration": "隐身"}'),
('BM06', 'Long Range Anti-Ship Missile', '蓝方', '反舰巡航导弹', 370.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海/隐身突防", "guidance": "惯导+GPS+红外成像+被动电子支援", "penetration": "隐身突防"}'),
('BM07', 'Harpoon', '蓝方', '反舰巡航导弹', 124.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导", "penetration": "低空突防"}'),
('BM08', 'Standoff Land Attack Missile (SLAM)', '蓝方', '对地巡航导弹', 110.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空巡航", "guidance": "惯导+GPS+红外成像+数据链"}'),
('BM09', 'Standoff Land Attack Missile - Extended Response', '蓝方', '对地/反舰巡航导弹', 270.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空巡航", "guidance": "惯导+GPS+红外成像+DSMAC+数据链"}'),
('BM10', 'Harpoon Block II', '蓝方', '反舰巡航导弹', 124.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导"}'),
('BM11', 'Harpoon Block II+', '蓝方', '反舰巡航导弹', 124.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导+数据链"}'),
('BM12', 'Harpoon Block IA (Air-launched)', '蓝方', '反舰巡航导弹', 120.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导"}'),
('BM13', 'Harpoon Block IA (Surface/Sub-launched)', '蓝方', '反舰巡航导弹', 92.6, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导"}'),
('BM14', 'Harpoon Block ID', '蓝方', '反舰巡航导弹', 240.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导+数据链", "penetration": "低空突防"}'),
('BM15', 'Harpoon Block IG', '蓝方', '反舰巡航导弹', 0.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空掠海", "guidance": "主动雷达末制导"}'), -- 命名口径不统一，先保留0.0
('BM16', '标准-6型防空导弹', '蓝方', '防空/反舰/反导', 240.0, '{"speed_mach": 3.5, "rcs": 0.1, "trajectory": "助推爬升+末段主动拦截", "guidance": "惯导/中段数据链+末段主动/半主动雷达"}'),
('BM17', 'THAAD Interceptor', '蓝方', '反导拦截弹', 200.0, '{"speed_mach": 8.0, "trajectory": "高空拦截", "guidance": "红外寻的+命中杀伤", "target_domain": "弹道导弹", "stealth": false}'),
('BM18', 'AIM-174B', '蓝方', '空对空导弹', 400.0, '{"speed_mach": 0.0, "rcs": 0.5, "trajectory": "高抛弹道", "guidance": "主动雷达末制导"}'),
('BM19', 'RIM-161 SM-3', '蓝方', '反导拦截弹', 700.0, '{"speed_mach": 3.68, "rcs": 0.5, "trajectory": "外大气层拦截", "guidance": "惯导+中段更新+红外动能杀伤"}'),
('BM20', 'SM-3 Block IIA', '蓝方', '反导拦截弹', 1200.0, '{"speed_mach": 13.2, "rcs": 0.5, "trajectory": "外大气层拦截", "guidance": "惯导+中段更新+红外动能杀伤"}'),
('BM21', 'SM-6', '蓝方', '多用途舰载导弹', 240.0, '{"speed_mach": 3.5, "rcs": 0.3, "trajectory": "助推爬升/末段机动拦截", "guidance": "惯导/中段数据链+末段主动雷达", "penetration": "低空突防"}'),
('BM22', 'SM-2 Block IIIB', '蓝方', '防空导弹', 167.0, '{"min_range_km": 10.0, "speed_mach": 3.5, "max_altitude_m": 20000.0, "min_altitude_m": 30.0, "reaction_time_sec": 10.0, "guidance": "半主动雷达加红外双模"}'),
('BM23', 'SM-6 Block I', '蓝方', '防空导弹', 240.0, '{"min_range_km": 15.0, "speed_mach": 3.5, "max_altitude_m": 33000.0, "min_altitude_m": 15.0, "reaction_time_sec": 8.0, "guidance": "主动雷达末制导"}'),
('BM24', 'SM-3 Block IIA', '蓝方', '反导拦截弹', 1200.0, '{"min_range_km": 50.0, "speed_mach": 13.2, "max_altitude_m": 1050000.0, "min_altitude_m": 70000.0, "reaction_time_sec": 15.0, "guidance": "红外动能杀伤"}'),
('BM25', 'ESSM Block II', '蓝方', '防空导弹', 50.0, '{"min_range_km": 1.5, "speed_mach": 4.0, "max_altitude_m": 15000.0, "min_altitude_m": 5.0, "reaction_time_sec": 6.0, "guidance": "主动雷达末制导"}'),
('BM26', 'RIM-116海拉姆Block2', '蓝方', '防空导弹', 15.0, '{"min_range_km": 0.5, "speed_mach": 2.8, "max_altitude_m": 5000.0, "min_altitude_m": 2.0, "reaction_time_sec": 3.0, "guidance": "被动射频加红外双模"}'),
('BM27', '密集阵Block 1B', '蓝方', '近防炮', 1.5, '{"min_range_km": 0.1, "speed_mach": 0.0, "max_altitude_m": 1500.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "自主雷达跟踪"}'),
('BM28', 'AN/SLQ-32(V)6', '蓝方', '电子战', 30.0, '{"min_range_km": 0.0, "speed_mach": 0.0, "max_altitude_m": 50000.0, "min_altitude_m": 0.0, "reaction_time_sec": 1.0, "guidance": "电子干扰"}'),
('BM29', 'Nulka有源诱饵', '蓝方', '诱饵', 5.0, '{"min_range_km": 0.0, "speed_mach": 0.0, "max_altitude_m": 200.0, "min_altitude_m": 0.0, "reaction_time_sec": 2.0, "guidance": "射频模拟"}'),
('BM30', 'RGM-84L 鱼叉 Block II', '蓝方', '反舰巡航导弹', 124.0, '{"speed_mach": 0.85, "trajectory": "低空掠海", "guidance": "主动雷达末制导", "stealth": false}'),
('BM31', 'ATACMS MGM-140B', '蓝方', '战术弹道导弹', 300.0, '{"speed_mach": 3.0, "trajectory": "高抛弹道", "guidance": "GPS/INS惯性导航", "stealth": false}'),
('BM32', 'AGM-158C LRASM', '蓝方', '隐身反舰导弹', 370.0, '{"speed_mach": 0.85, "trajectory": "低空掠海/隐身突防", "guidance": "被动射频与红外成像双模", "stealth": true}'),
('BM33', 'AGM-88G AARGM-ER', '蓝方', '先进反辐射导弹', 300.0, '{"speed_mach": 2.0, "trajectory": "高抛弹道", "guidance": "被动雷达与毫米波主动复合", "stealth": false}'),
('BM34', 'RUM-139 VL-ASROC (阿斯洛克)', '蓝方', '反潜导弹', 22.0, '{"speed_mach": 0.8, "trajectory": "弹道转水下", "guidance": "声呐主被动复合", "target_domain": "水下"}'),
('BM35', 'Mk 54 轻型航空鱼雷', '蓝方', '鱼雷', 10.0, '{"speed_mach": 0.07, "trajectory": "水下航行", "guidance": "主被动声呐", "target_domain": "水下"}'),
('BM36', 'AIM-120D AMRAAM', '蓝方', '空对空导弹', 160.0, '{"speed_mach": 4.0, "trajectory": "高抛弹道", "guidance": "双向数据链加主动雷达", "target_domain": "空中"}'),
('BM37', 'AIM-9X Sidewinder', '蓝方', '空对空导弹', 35.0, '{"speed_mach": 2.5, "trajectory": "直接拦截", "guidance": "红外成像", "target_domain": "空中"}'),
('BM38', 'BGM-109 Tomahawk Land Attack Missile', '蓝方', '巡航导弹', 1600.0, '{"speed_mach": 0.74, "trajectory": "低空巡航/地形匹配", "guidance": "惯导+GPS+地形匹配+末段景象匹配", "target_domain": "陆上", "stealth": false}'),
('BM39', 'Mk 48 ADCAP Heavyweight Torpedo', '蓝方', '重型鱼雷', 50.0, '{"speed_mach": 0.11, "trajectory": "水下航行", "guidance": "线导+主/被动声呐", "target_domain": "水下/水面", "warhead_type": "重型反舰反潜"}'),
('BM40', 'PAC-3 MSE Interceptor', '蓝方', '防空/反导拦截弹', 60.0, '{"speed_mach": 4.5, "trajectory": "直接拦截", "guidance": "主动雷达末制导+命中杀伤", "target_domain": "弹道导弹/巡航导弹/飞机", "stealth": false}'),

-- ==========================================
-- 2. 红方导弹 (Red Missiles)
-- ==========================================
('RM01', '鹰击-18反舰导弹', '红方', '反舰导弹', 540.0, '{"speed_mach": 3.0, "rcs": 0.1, "trajectory": "亚超结合", "guidance": "主动雷达末制导", "penetration": "亚超结合"}'),
('RM02', '鹰击-12超音速反舰导弹', '红方', '反舰导弹', 400.0, '{"speed_mach": 4.0, "rcs": 0.2, "trajectory": "高低弹道", "guidance": "主动雷达末制导", "penetration": "掠海突防"}'),
('RM03', '鹰击-62远程反舰导弹', '红方', '反舰导弹', 400.0, '{"speed_mach": 0.8, "rcs": 0.3, "trajectory": "低空弹道", "guidance": "主动雷达末制导", "penetration": "掠海突防"}'),
('RM04', '鹰击-83K空射反舰导弹', '红方', '反舰导弹', 180.0, '{"speed_mach": 0.9, "rcs": 0.1, "trajectory": "低空弹道", "guidance": "主动雷达末制导", "penetration": "掠海突防"}'),
('RM05', 'Kh-31A超音速反舰导弹', '红方', '反舰导弹', 160.0, '{"speed_mach": 3.5, "rcs": 0.15, "trajectory": "高低弹道", "guidance": "主动雷达末制导", "penetration": "高空俯冲"}'),
('RM06', 'P-800缟玛瑙反舰导弹', '红方', '反舰导弹', 300.0, '{"speed_mach": 2.5, "rcs": 0.2, "trajectory": "高低弹道", "guidance": "主动雷达末制导", "penetration": "掠海突防"}'),
('RM07', '长剑-10K巡航导弹', '红方', '巡航导弹', 1500.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空巡航", "guidance": "惯导加卫星加地形匹配", "penetration": "掠海突防"}'),
('RM08', 'Dong Feng-11', '红方', '短程弹道导弹', 600.0, '{"speed_mach": 6.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "惯导加卫星", "penetration": "弹道突防"}'),
('RM09', 'DF-12(M20)', '红方', '弹道导弹', 280.0, '{"speed_mach": 0.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "惯导加卫星", "penetration": "机动飞行"}'),
('RM10', 'DF-17', '红方', '高超音速导弹', 1225.0, '{"speed_mach": 0.0, "rcs": 0.3, "trajectory": "弹道+高超滑翔", "guidance": "惯导加卫星", "penetration": "高超音速滑翔"}'),
('RM11', '东风-21', '红方', '弹道导弹', 2000.0, '{"speed_mach": 0.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "惯导加卫星", "penetration": "弹道突防"}'),
('RM12', '东风-26', '红方', '反舰弹道导弹', 5000.0, '{"speed_mach": 0.0, "rcs": 0.1, "trajectory": "弹道", "guidance": "雷达末制导", "penetration": "弹道突防"}'),
('RM13', 'Ju Lang-2', '红方', '弹道导弹', 8000.0, '{"speed_mach": 6.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "惯导加卫星", "penetration": "突防诱饵"}'),
('RM14', 'Hong Niao-1A', '红方', '巡航导弹', 600.0, '{"speed_mach": 0.8, "rcs": 0.1, "trajectory": "低空巡航", "guidance": "主动雷达末制导", "penetration": "低空突防"}'),
('RM15', '长剑-100(CJ-100)', '红方', '超音速巡航导弹', 4000.0, '{"speed_mach": 1.0, "rcs": 0.3, "trajectory": "高低弹道", "guidance": "惯导加卫星", "penetration": "全程超音速突防"}'),
('RM16', 'DF-21D', '红方', '反舰弹道导弹', 1550.0, '{"speed_mach": 0.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "雷达末制导", "penetration": "弹道突防"}'),
('RM17', 'DF-26B', '红方', '反舰弹道导弹', 4000.0, '{"speed_mach": 0.0, "rcs": 0.5, "trajectory": "弹道", "guidance": "雷达末制导", "penetration": "弹道突防"}'),
('RM18', '长剑-10K (CJ-10K)', '红方', '陆攻巡航导弹', 1500.0, '{"speed_mach": 0.75, "trajectory": "地形匹配低空飞行", "guidance": "惯导+地形匹配+景象匹配", "stealth": false}'),
('RM19', '东风-26B (DF-26B)', '红方', '反舰弹道导弹', 4000.0, '{"speed_mach": 18.0, "trajectory": "高抛弹道", "guidance": "雷达与红外复合末制导", "stealth": false}'),
('RM20', '鹰击-91反辐射型 (YJ-91)', '红方', '反辐射导弹', 120.0, '{"speed_mach": 3.5, "trajectory": "高空俯冲弹道", "guidance": "被动雷达导引头", "stealth": false}'),
('RM21', '鱼-8 火箭助飞鱼雷', '红方', '反潜导弹', 50.0, '{"speed_mach": 0.8, "trajectory": "弹道转水下", "guidance": "声呐主被动复合", "target_domain": "水下"}'),
('RM22', '鱼-11 航空反潜鱼雷', '红方', '鱼雷', 10.0, '{"speed_mach": 0.08, "trajectory": "水下航行", "guidance": "尾流自导加声呐", "target_domain": "水下"}'),
('RM23', '霹雳-15 (PL-15) 远距空空导弹', '红方', '空对空导弹', 200.0, '{"speed_mach": 4.0, "trajectory": "高抛弹道", "guidance": "双向数据链加主动雷达", "target_domain": "空中"}'),
('RM24', '霹雳-10 (PL-10) 近距格斗弹', '红方', '空对空导弹', 20.0, '{"speed_mach": 3.0, "trajectory": "直接拦截", "guidance": "红外成像(离轴发射)", "target_domain": "空中"}'),
('RM25', '海红旗-9B防空导弹', '红方', '地对空/舰对空导弹', 200.0, '{"speed_mach": 4.2, "trajectory": "高空拦截", "guidance": "主动/半主动雷达复合", "target_domain": "中远程拦截"}'),
('RM26', '海红旗-16B近程防空导弹', '红方', '地对空/舰对空导弹', 70.0, '{"speed_mach": 3.8, "trajectory": "中程拦截", "guidance": "半主动/主动雷达", "target_domain": "中程拦截"}'),
('RM27', '鱼-6 (Yu-6) 重型鱼雷', '红方', '重型鱼雷', 45.0, '{"speed_mach": 0.1, "trajectory": "水下航行", "guidance": "线导+主/被动声呐", "target_domain": "水下/水面", "warhead_type": "重型反舰反潜"}'),
('RM28', '鹰击-83 舰载反舰导弹', '红方', '反舰导弹', 180.0,'{"speed_mach": 0.9, "trajectory": "低空掠海", "guidance": "主动雷达末制导", "penetration": "掠海突防", "target_domain": "水面"}'),
('RM29', '舰载对陆巡航导弹', '红方', '陆攻巡航导弹', 1500.0,'{"speed_mach": 0.8, "trajectory": "低空巡航/地形匹配", "guidance": "惯导+卫星+末段景象匹配", "penetration": "低空突防", "target_domain": "陆上"}'),
-- ==========================================
-- 3. 蓝方舰载/搜索雷达 (Blue Radars)
-- ==========================================
('BR01', 'AN/SPY-1', '蓝方', '多功能相控阵雷达', 370.0, '{"features": "PESA 3D雷达"}'),
('BR02', 'SPY-1A', '蓝方', '多功能相控阵雷达', 370.0, '{"features": "首次生产型号"}'),
('BR03', 'SPY-1B', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "VLSI技术"}'),
('BR04', 'SPY-1B(V)', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "动目标指示"}'),
('BR05', 'SPY-1D', '蓝方', '多功能相控阵雷达', 370.0, '{"features": "伯克级专用"}'),
('BR06', 'SPY-1D(V)', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "近海升级"}'),
('BR07', 'SPY-1E/SPY-2', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "唯一AESA"}'),
('BR08', 'AN/SPY-4', '蓝方', '搜索雷达', 0.0, '{"features": "体搜索"}'),
('BR09', 'AN/APG-77', '蓝方', '多功能相控阵雷达', 510.0, '{"features": "F-22配备"}'),
('BR10', 'AN/APG-81', '蓝方', '火控雷达', 0.0, '{"features": "F-35配备"}'),
('BR11', 'LRDR', '蓝方', '早期预警雷达', 0.0, '{"features": "氮化镓AESA"}'),
('BR12', 'AN/SPY-7(V)1', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "宙斯盾BMD"}'),
('BR13', 'AN/SPY-6', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "伯克Flight III"}'),
('BR14', 'AN/SPY-7(V)2', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "西班牙F110"}'),
('BR15', 'AN/SPY-7(V)3', '蓝方', '多功能相控阵雷达', 0.0, '{"features": "加拿大河流级"}'),

-- ==========================================
-- 4. 红/蓝方陆基预警雷达 (Land Radars)
-- ==========================================
('LRAD-B01', 'AN/TPY-2', '蓝方', 'X波段弹道导弹预警雷达', 200.0, '{"band": "X波段", "detect_rcs_min": 0.01, "mobility": "机动式", "features": "萨德系统配套雷达，也可前沿部署预警"}'),
('LRAD-B02', 'AN/TPS-117', '蓝方', '三维对空搜索雷达', 470.0, '{"band": "L波段", "detect_rcs_min": 0.1, "mobility": "固定式", "features": "通用动力研发，远程防空预警"}'),
('LRAD-B03', 'AN/FPS-115', '蓝方', 'PAVE PAWS早期预警雷达', 5000.0, '{"band": "UHF波段", "detect_rcs_min": 1.0, "mobility": "固定式", "features": "导弹预警雷达网络，探测洲际弹道导弹"}'),
('LRAD-R01', 'JY-27A', '红方', '米波反隐身远程警戒雷达', 500.0, '{"band": "VHF波段", "detect_rcs_min": 0.01, "mobility": "机动式", "features": "米波数字化AESA，优异反隐身性能，可探测F-22/F-35"}'),
('LRAD-R02', 'YLC-8B', '红方', 'UHF波段反隐身雷达', 550.0, '{"band": "UHF波段", "detect_rcs_min": 0.005, "mobility": "机动式", "features": "第四代反隐身雷达，全方位覆盖，多目标跟踪"}'),
('LRAD-R03', 'JL-3D-31B', '红方', 'P波段远程预警相控阵', 600.0, '{"band": "P波段", "detect_rcs_min": 0.01, "mobility": "固定式", "features": "国土防空预警骨干，探测弹道导弹和隐身目标"}'),

-- ==========================================
-- 5. 电子战与侦察载荷 (EW/Sensors)
-- ==========================================
('RE01', 'RKZ-930 伴随式电子干扰吊舱', '红方', '电子战载荷', 150.0, '{"features": "全频段压制, 可制造 THREAT_ZONE", "guidance": "电磁干扰", "target_domain": "电磁"}'),
('RE02', '机载相控阵预警雷达 (空警500)', '红方', '机载雷达', 470.0, '{"features": "数字阵列雷达, 消除地平线与低山盲区", "mobility": "空中机动"}'),
('RE03', '346B型舰载双波段有源相控阵雷达', '红方', '舰载多功能相控阵雷达', 550.0, '{"band": "S波段/双波段体系", "features": "055型驱逐舰主雷达，四面阵，区域防空与多目标跟踪", "mobility": "舰载固定"}'),
('RE04', '346A型舰载有源相控阵雷达', '红方', '舰载多功能相控阵雷达', 450.0, '{"band": "S波段", "features": "052D型驱逐舰主雷达，四面阵，多目标搜索与火控支援", "mobility": "舰载固定"}'),
('BE01', 'AN/ALQ-99 战术干扰系统', '蓝方', '电子战载荷', 160.0, '{"features": "高功率压制, 可制造 THREAT_ZONE", "guidance": "电磁干扰", "target_domain": "电磁"}'),
('BE02', 'AN/APY-9 预警雷达 (E-2D)', '蓝方', '机载雷达', 550.0, '{"features": "UHF波段反隐身, 消除地形盲区", "mobility": "空中机动"}'),
('BE03', 'AN/MPQ-65 Patriot Fire Control Radar', '蓝方', '地基防空火控雷达', 170.0, '{"band": "G/H波段", "features": "Patriot体系火控/搜索雷达，扇区覆盖", "mobility": "机动式"}'),
('BE04', 'LTAMDS (Lower Tier Air and Missile Defense Sensor)', '蓝方', '地基防空火控雷达', 200.0, '{"band": "多面阵AESA", "features": "Patriot新一代雷达，360度覆盖，替代AN/MPQ-65", "mobility": "机动式"}');

-- 插入整合后的红蓝平台数据
INSERT INTO military_platforms (platform_id, name, faction, domain, platform_type, max_speed_kmh) VALUES
-- ==========================================
-- 蓝方平台 (全部为海基)
-- ==========================================
('BP01', '伯克级驱逐舰', '蓝方', '海基', '驱逐舰', 30.0),
('BP02', '提康德罗加级巡洋舰', '蓝方', '海基', '巡洋舰', 32.0),
('BP03', '伯克III级(阿利伯克级)', '蓝方', '海基', '驱逐舰', 30.0),
('BP04', 'DDG-51~90(阿利伯克级)', '蓝方', '海基', '驱逐舰', 30.0),
('BP05', 'DDG-91~124(阿利伯克级)', '蓝方', '海基', '驱逐舰', 30.0),
('BP06', 'DDG-125起(阿利伯克级)', '蓝方', '海基', '驱逐舰', 30.0),
('BP07', '尼米兹级航空母舰', '蓝方', '海基', '航空母舰', 30.0),
('BP08', 'F-35C 闪电II隐身战斗机', '蓝方', '空基', '舰载战斗机', 1930.0),
('BP09', 'E-2D 高级鹰眼预警机', '蓝方', '空基', '预警机', 648.0),       -- 破解高山阻挡的核心
('BP10', 'EA-18G 咆哮者电子战机', '蓝方', '空基', '电子战机', 1900.0),      -- 制造或破解 THREAT_ZONE 的核心
('BP11', '弗吉尼亚级攻击核潜艇', '蓝方', '海基', '核潜艇', 46.0),          -- 触发 SHALLOW_WATER 的蓝方选手
('BP12', '爱国者PAC-3防空导弹营', '蓝方', '陆基', '陆基防空营', 0.0),       -- 部署在岛礁上的防空伞
('BP13', '萨德(THAAD)反导阵地', '蓝方', '陆基', '反导阵地', 0.0),
-- ==========================================
-- 红方平台 (涵盖陆、海、空三位一体)
-- ==========================================
('RP01', '岸基鹰击-18发射营', '红方', '陆基', '岸基导弹营', 0.0),
('RP02', '岸基鹰击-62发射营', '红方', '陆基', '岸基导弹营', 0.0),
('RP03', '052D型导弹驱逐舰', '红方', '海基', '驱逐舰', 30.0),
('RP04', '055型万吨驱逐舰', '红方', '海基', '驱逐舰', 30.0),
('RP05', '093型攻击核潜艇', '红方', '海基', '核潜艇', 33.0),
('RP06', '轰-6K远程轰炸机', '红方', '空基', '轰炸机', 470.0),
('RP07', '歼-16多用途战斗机', '红方', '空基', '歼击轰炸机', 1100.0),
('RP08', '052D型(旅洋III级)', '红方', '海基', '导弹驱逐舰', 30.0),
('RP09', '052DL型驱逐舰', '红方', '海基', '导弹驱逐舰', 30.0),
('RP10', '054A型护卫舰', '红方', '海基', '护卫舰', 29.0),
('RP11', '052C型驱逐舰', '红方', '海基', '驱逐舰', 29.0),
('RP12', '空警-500 (KJ-500) 预警机', '红方', '空基', '预警机', 570.0),       -- 红方的天眼
('RP13', '歼-16D 电子战机', '红方', '空基', '电子战机', 2200.0),           -- 红方的电磁压制先锋
('RP14', '高新6号反潜巡逻机 (KQ-200)', '红方', '空基', '反潜机', 660.0),     -- 浅水区猎杀潜艇的死神
('RP15', '火箭军东风-26发射旅', '红方', '陆基', '弹道导弹旅', 0.0);        -- 之前只有反舰导弹营，需要弹道导弹旅来发高抛弹道

INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES

-- RP01 岸基鹰击-18发射营
('RP01', 'RM01', 12),

-- RP02 岸基鹰击-62发射营
('RP02', 'RM03', 12),

-- RP03 052D型导弹驱逐舰
('RP03', 'RM01', 8),
('RP03', 'RM25', 48),
('RP03', 'RM21', 8),
('RP03', 'RE04', 1),

-- RP04 055型万吨驱逐舰
('RP04', 'RM01', 16),
('RP04', 'RM25', 64),
('RP04', 'RM21', 8),
('RP04', 'RE03', 1),

-- RP05 093型攻击核潜艇
('RP05', 'RM01', 8),
('RP05', 'RM27', 12),

-- RP06 轰-6K
('RP06', 'RM18', 6),

-- RP07 歼-16
('RP07', 'RM04', 2),
('RP07', 'RM23', 4),
('RP07', 'RM24', 2),

-- RP08 052D型(旅洋III级)
('RP08', 'RM01', 8),
('RP08', 'RM25', 48),
('RP08', 'RM21', 8),
('RP08', 'RE04', 1),

-- RP09 052DL型驱逐舰
('RP09', 'RM01', 8),
('RP09', 'RM25', 48),
('RP09', 'RM21', 8),
('RP09', 'RE04', 1),

-- RP10 054A型护卫舰
-- 说明：你现有库里缺比较合适的舰载YJ-83条目，这里先保守配成防空+反潜型
('RP10', 'RM26', 32),
('RP10', 'RM21', 8),

-- RP11 052C型驱逐舰
('RP11', 'RM01', 8),
('RP11', 'RM25', 48),

-- RP12 空警-500
('RP12', 'RE02', 1),

-- RP13 歼-16D
('RP13', 'RE01', 2),
('RP13', 'RM20', 2),
('RP13', 'RM23', 2),
('RP13', 'RM24', 2),

-- RP14 KQ-200
('RP14', 'RM22', 4),

-- RP15 东风-26发射旅
('RP15', 'RM19', 36);

-- =========================================================
-- 3) 重新写入蓝方已部署平台挂载
-- =========================================================
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES

-- BP01 伯克级驱逐舰
('BP01', 'BM30', 8),
('BP01', 'BM23', 24),
('BP01', 'BM25', 32),
('BP01', 'BM34', 8),
('BP01', 'BM27', 2),
('BP01', 'BM28', 1),
('BP01', 'BR05', 1),

-- BP02 提康德罗加级巡洋舰
('BP02', 'BM30', 8),
('BP02', 'BM23', 24),
('BP02', 'BM24', 12),
('BP02', 'BM25', 16),
('BP02', 'BM34', 8),
('BP02', 'BM28', 1),
('BP02', 'BR03', 1),

-- BP03 伯克III级
('BP03', 'BM23', 24),
('BP03', 'BM24', 8),
('BP03', 'BM25', 32),
('BP03', 'BM34', 8),
('BP03', 'BM27', 2),
('BP03', 'BM28', 1),
('BP03', 'BR13', 1),

-- BP04 DDG-51~90(阿利伯克级)
('BP04', 'BM30', 8),
('BP04', 'BM22', 24),
('BP04', 'BM25', 16),
('BP04', 'BM34', 8),
('BP04', 'BM27', 2),
('BP04', 'BR05', 1),

-- BP05 DDG-91~124(阿利伯克级)
('BP05', 'BM30', 8),
('BP05', 'BM23', 24),
('BP05', 'BM25', 16),
('BP05', 'BM34', 8),
('BP05', 'BM27', 2),
('BP05', 'BM28', 1),
('BP05', 'BR05', 1),

-- BP06 DDG-125起(阿利伯克级)
('BP06', 'BM23', 24),
('BP06', 'BM24', 8),
('BP06', 'BM25', 32),
('BP06', 'BM34', 8),
('BP06', 'BM27', 2),
('BP06', 'BM28', 1),
('BP06', 'BR13', 1),

-- BP07 尼米兹级航母
('BP07', 'BM25', 16),
('BP07', 'BM26', 42),
('BP07', 'BM27', 3),

-- BP08 F-35C
('BP08', 'BM36', 4),
('BP08', 'BM37', 2),

-- BP09 E-2D
('BP09', 'BE02', 1),

-- BP10 EA-18G
('BP10', 'BE01', 2),
('BP10', 'BM33', 2),
('BP10', 'BM36', 2),

-- BP11 弗吉尼亚级攻击核潜艇
('BP11', 'BM38', 12),
('BP11', 'BM39', 26),

-- BP12 爱国者PAC-3防空导弹营
('BP12', 'BM40', 16),
('BP12', 'BE03', 1),

-- BP13 THAAD反导阵地
('BP13', 'BM17', 48),
('BP13', 'LRAD-B01', 1);

-- =========================================================
-- A. 修正你当前脚本里容易导致题型单一的平台挂载
--    只做增强，不整体重删
-- =========================================================

-- 1) 轰-6K：除了CJ-10K，还应具备反舰打击能力
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('RP06', 'RM02', 4);   -- 鹰击-12超音速反舰导弹

-- 2) 歼-16：补一组反辐射/压制能力，增强对陆/SEAD题型
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('RP07', 'RM20', 2);   -- YJ-91 反辐射导弹

-- 3) 052C：补反潜链，避免它在问答里只剩防空/反舰
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('RP11', 'RM21', 8);   -- 鱼-8 火箭助飞鱼雷

-- 4) 054A：在你缺YJ-83条目的前提下，先给一个保守反舰补位
--    用RM03(鹰击-62)只是为了支撑问答生成，不是严格舰型实装口径
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('RP10', 'RM03', 4);

-- 5) 055 / 052D / 052DL / 052D(旅洋III)：补电子战/体系对抗载荷表达
--    你库里没有红方舰载电子战条目，这里暂不硬加，保留现状

-- =========================================================
-- B. 蓝方平台增强
-- =========================================================

-- 6) 伯克/提康/伯克III/各批次伯克：补Nulka诱饵
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('BP01', 'BM29', 4),
('BP02', 'BM29', 4),
('BP03', 'BM29', 4),
('BP04', 'BM29', 4),
('BP05', 'BM29', 4),
('BP06', 'BM29', 4);

-- 7) F-35C：补对海/对地打击挂载，避免它只能出空空题
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('BP08', 'BM32', 2),   -- AGM-158C LRASM
('BP08', 'BM05', 2);   -- JASSM

-- 8) EA-18G：补近距自卫弹，增强合理性
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('BP10', 'BM37', 2);   -- AIM-9X

-- 9) 弗吉尼亚级：补一组“可替代的远程对海打击”能力
--    你现有库里没有更标准的潜射反舰导弹条目，这里不强行加Harpoon，先保留Tomahawk + Mk48

-- 10) 尼米兹级：补电子战/诱饵层，增强末端防御题
INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('BP07', 'BM29', 6);

INSERT INTO platform_loadout (platform_id, equip_id, quantity) VALUES
('RP10', 'RM28', 8),   -- 054A 更合理的反舰主武器
('RP11', 'RM29', 8),   -- 052C 增加对陆能力
('RP03', 'RM29', 8),   -- 052D 增加对陆能力
('RP08', 'RM29', 8),   -- 052D(旅洋III) 增加对陆能力
('RP09', 'RM29', 8),   -- 052DL 增加对陆能力
('RP04', 'RM29', 12);  -- 055 增加对陆能力