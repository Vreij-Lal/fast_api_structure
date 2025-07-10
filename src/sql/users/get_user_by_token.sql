SELECT id,
       token,
       role
FROM users
WHERE token = :token
LIMIT 1;
