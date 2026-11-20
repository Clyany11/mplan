-- 创建并切换到你的独立推演数据库
CREATE DATABASE IF NOT EXISTS mdqa CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE mdqa;
-- 新连接仍应使用 mysql --default-character-set=utf8mb4 或 SET NAMES utf8mb4。
SET NAMES utf8mb4;

-- 1. 战场平台载具总表 (Platform)
-- 记录所有“能动、能载物”的实体
CREATE TABLE military_platforms (
    platform_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    faction VARCHAR(20),       -- '红方' 或 '蓝方'
    domain VARCHAR(20),        -- '海基', '陆基', '空基'
    platform_type VARCHAR(50), -- '驱逐舰', '岸基营', '战斗机'等
    max_speed_kmh FLOAT        -- 平台本身的最高移动速度
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. 武器装备总表 (Equipment)
-- 记录所有武器、雷达的固定物理参数
CREATE TABLE equipment_catalog (
    equip_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    faction VARCHAR(20),
    category VARCHAR(50),      -- '反舰导弹', '防空导弹', '预警雷达'等
    max_range_km FLOAT,        -- 核心数值：大模型比对距离的最重要依据
    core_specs JSON            -- 【魔法列】：存放不规则的专属属性 (如速度马赫、RCS、波段)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- -- 3. 平台搭载配置表 (Loadout - 关联表)
-- -- 记录谁带了什么，带了多少
-- CREATE TABLE platform_loadout (
--     platform_id VARCHAR(20),
--     equip_id VARCHAR(20),
--     quantity INT DEFAULT 1,
--     PRIMARY KEY (platform_id, equip_id)
-- );

-- -- 4. 阵地实时环境表 (Environment)
-- -- 这里的 loc_id 必须与 Neo4j 里的阵地 ID 保持完全一致！
-- CREATE TABLE environment_data (
--     loc_id VARCHAR(20) PRIMARY KEY,
--     loc_name VARCHAR(80),
--     weather VARCHAR(50),       -- '晴朗', '暴雨', '大雾'
--     mud_index FLOAT,           -- 泥泞指数 (影响陆基机动)
--     em_interference VARCHAR(20)-- 电磁干扰 ('无', '轻度', '严重')
-- );

-- -- 5. 战术规则拦截表 (Rules)
-- -- 提供给大模型算成功率的基线
-- CREATE TABLE interception_rules (
--     rule_id INT AUTO_INCREMENT PRIMARY KEY,
--     interceptor_id VARCHAR(20),  -- 拦截武器ID (如密集阵的ID)
--     target_category VARCHAR(50), -- 目标类型 (如 '超音速反舰导弹')
--     base_success_rate FLOAT      -- 基线拦截率 (0.0 ~ 1.0)
-- );

-- 修复：数据文件含有 platform_loadout 的 250 条 INSERT，必须创建对应表。
CREATE TABLE IF NOT EXISTS platform_loadout (
    platform_id VARCHAR(20) NOT NULL,
    equip_id VARCHAR(20) NOT NULL,
    quantity INT NOT NULL DEFAULT 1,
    PRIMARY KEY (platform_id, equip_id),
    KEY idx_loadout_equip_id (equip_id),
    CONSTRAINT fk_loadout_platform FOREIGN KEY (platform_id)
        REFERENCES military_platforms(platform_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_loadout_equipment FOREIGN KEY (equip_id)
        REFERENCES equipment_catalog(equip_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT chk_loadout_positive_qty CHECK (quantity > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
