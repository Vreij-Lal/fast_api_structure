INSERT INTO users (
  first_name,
  last_name,
  email,
  salt,
  password,
  created_at,
  created_by,
  is_active,
  role
) VALUES (
  :first_name,
  :last_name,
  :email,
  :salt,
  :password,
  :created_at,
  :created_by,
  :is_active,
  :role
);
