UPDATE users
SET
  first_name   = :first_name,
  last_name    = :last_name,
  email        = :email,
  salt         = :salt,
  password     = :password,
  created_at   = :created_at,
  created_by   = :created_by,
  updated_at   = :updated_at,
  updated_by   = :updated_by,
  is_active    = 1,
  role         = :role
WHERE id = :id;
