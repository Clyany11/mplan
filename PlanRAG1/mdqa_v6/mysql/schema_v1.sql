-- 创建并切换到你的独立推演数据库
CREATE DATABASE IF NOT EXISTS mdqa;
USE mdqa;

-- 1. 战场平台载具总表 (Platform)
-- 记录所有“能动、能载物”的实体
CREATE TABLE military_platforms (
    platform_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    faction VARCHAR(20),       -- '红方' 或 '蓝方'
    domain VARCHAR(20),        -- '海基', '陆基', '空基'
    platform_type VARCHAR(50), -- '驱逐舰', '岸基营', '战斗机'等
    max_speed_kmh FLOAT        -- 平台本身的最高移动速度
);

-- 2. 武器装备总表 (Equipment)
-- 记录所有武器、雷达的固定物理参数
CREATE TABLE equipment_catalog (
    equip_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(80) NOT NULL,
    faction VARCHAR(20),
    category VARCHAR(50),      -- '反舰导弹', '防空导弹', '预警雷达'等
    max_range_km FLOAT,        -- 核心数值：大模型比对距离的最重要依据
    core_specs JSON            -- 【魔法列】：存放不规则的专属属性 (如速度马赫、RCS、波段)
);


CREATE TABLE IF NOT EXISTS platform_loadout (
    platform_id VARCHAR(20) NOT NULL,
    equip_id VARCHAR(20) NOT NULL,
    quantity INT NOT NULL DEFAULT 1,

    PRIMARY KEY (platform_id, equip_id),

    KEY idx_loadout_equip_id (equip_id),

    CONSTRAINT fk_loadout_platform
        FOREIGN KEY (platform_id)
        REFERENCES military_platforms(platform_id),

    CONSTRAINT fk_loadout_equipment
        FOREIGN KEY (equip_id)
        REFERENCES equipment_catalog(equip_id),

    CONSTRAINT chk_loadout_positive_qty
        CHECK (quantity > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
