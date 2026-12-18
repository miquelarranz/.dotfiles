-- First migration. Plain SQL, applied in file-name order by src/server/migrate.ts.
create table if not exists app_info (
  key text primary key,
  value text not null
);
