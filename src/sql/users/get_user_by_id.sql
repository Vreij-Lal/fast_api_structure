SELECT
  id,
  first_name,
  last_name,
  email,
  salt,
  password,
  created_at,
  created_by,
  updated_at,
  updated_by,
  is_active,
  token,
role
FROM users
WHERE id = :id
LIMIT 1;