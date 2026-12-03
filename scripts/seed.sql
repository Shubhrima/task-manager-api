-- 999 fake users (no real password hash; they never log in)
INSERT INTO users (username, hashed_password)
SELECT 'seed_user_' || g, 'not-a-real-hash'
FROM generate_series(1, 999) g;

-- 500,000 tasks spread evenly across ALL users (including "loadtest")
INSERT INTO tasks (title, description, done, created_at, owner_id)
SELECT 'Task ' || g, 'Seeded task ' || g, (g % 2 = 0), now(), u.id
FROM generate_series(1, 500000) g
JOIN (
    SELECT id, row_number() OVER (ORDER BY id) - 1 AS rn FROM users
) u ON u.rn = g % (SELECT count(*) FROM users);

ANALYZE tasks;