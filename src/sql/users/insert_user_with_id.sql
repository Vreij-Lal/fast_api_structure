INSERT INTO users (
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
  role
) VALUES (
  :id,
  :first_name,
  :last_name,
  :email,
  :salt,
  :password,
  :created_at,
  :created_by,
  :updated_at,
  :updated_by,
  1,
  :role
);
