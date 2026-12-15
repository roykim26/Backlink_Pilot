-- BacklinkPilot V1.0 初始关键词种子（规格 §5.2：9 条日语 + 6 条英语）
-- 与迁移 9c1f4a7b2e10 中的种子保持一致；在迁移完成后如需手工重放可执行本文件。
BEGIN;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格情報 サイト リンク集', 'ja', 'JP', 100, true, 'initial_seed_v1', 'link_directory', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格試験 おすすめサイト', 'ja', 'JP', 90, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格取得 役立つサイト', 'ja', 'JP', 80, true, 'initial_seed_v1', 'career_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('教育関連 リンク集', 'ja', 'JP', 70, true, 'initial_seed_v1', 'link_directory', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('就職 資格情報 サイト', 'ja', 'JP', 60, true, 'initial_seed_v1', 'career_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格試験 情報サイト', 'ja', 'JP', 50, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('キャリア 資格 情報', 'ja', 'JP', 40, true, 'initial_seed_v1', 'career_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格 リソース', 'ja', 'JP', 30, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('資格試験 参考サイト', 'ja', 'JP', 20, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('professional certification resources', 'en', 'US', 100, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('career qualification resources', 'en', 'US', 90, true, 'initial_seed_v1', 'career_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('education resource directory', 'en', 'US', 80, true, 'initial_seed_v1', 'link_directory', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('certification exam information', 'en', 'US', 70, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('career development resources', 'en', 'US', 60, true, 'initial_seed_v1', 'career_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
INSERT INTO keywords (keyword, language, country_code, priority, enabled, notes, category, run_frequency)
VALUES ('useful certification websites', 'en', 'US', 50, true, 'initial_seed_v1', 'exam_resources', 'daily')
ON CONFLICT (lower(keyword), language, country_code) DO NOTHING;
COMMIT;
