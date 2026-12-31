-- 139: SC500D Geçiş Terminali (F1) şeması.
-- Mevcut tablolara ALTER / DROP yapılmaz; tüm nesneler ekleyici ve idempotenttir.
-- Modül platform_modules tablosunda varsayılan FALSE (KAPALI) eklenir.

CREATE TABLE IF NOT EXISTS sc500_bridges (
  id BIGSERIAL PRIMARY KEY,
  site_code BIGINT NOT NULL,
  bridge_uid TEXT NOT NULL,
  name TEXT NOT NULL,
  key_hash TEXT NOT NULL,
  key_last4 TEXT NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  revoked_at TIMESTAMPTZ,
  claimed_at TIMESTAMPTZ,
  last_seen_at TIMESTAMPTZ,
  app_version TEXT,
  last_status JSONB,
  created_by INTEGER,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_sc500_bridges_uid CHECK (bridge_uid ~ '^[A-Za-z0-9_-]{3,64}$'),
  CONSTRAINT chk_sc500_bridges_name CHECK (char_length(name) BETWEEN 1 AND 80),
  CONSTRAINT chk_sc500_bridges_revoked CHECK (is_active = (revoked_at IS NULL))
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridges_site_code_fkey' AND conrelid = 'sc500_bridges'::regclass
  ) THEN
    ALTER TABLE sc500_bridges ADD CONSTRAINT sc500_bridges_site_code_fkey FOREIGN KEY (site_code) REFERENCES sites(site_code) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridges_created_by_fkey' AND conrelid = 'sc500_bridges'::regclass
  ) THEN
    ALTER TABLE sc500_bridges ADD CONSTRAINT sc500_bridges_created_by_fkey FOREIGN KEY (created_by) REFERENCES users(user_code) ON DELETE SET NULL;
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_bridges_site_uid_active ON sc500_bridges (site_code, bridge_uid) WHERE is_active;

CREATE TABLE IF NOT EXISTS sc500_bridge_devices (
  id BIGSERIAL PRIMARY KEY,
  site_code BIGINT NOT NULL,
  bridge_id BIGINT NOT NULL,
  device_sn TEXT NOT NULL,
  door_id BIGINT,
  local_uid TEXT NOT NULL,
  local_control_token_enc TEXT,
  local_ip TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  last_seen_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_sc500_devices_local_uid CHECK (local_uid ~ '^[0-9A-Z_-]{4,32}$')
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_devices_site_code_fkey' AND conrelid = 'sc500_bridge_devices'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_devices ADD CONSTRAINT sc500_bridge_devices_site_code_fkey FOREIGN KEY (site_code) REFERENCES sites(site_code) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_devices_bridge_id_fkey' AND conrelid = 'sc500_bridge_devices'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_devices ADD CONSTRAINT sc500_bridge_devices_bridge_id_fkey FOREIGN KEY (bridge_id) REFERENCES sc500_bridges(id) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_devices_door_id_fkey' AND conrelid = 'sc500_bridge_devices'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_devices ADD CONSTRAINT sc500_bridge_devices_door_id_fkey FOREIGN KEY (door_id) REFERENCES site_doors(id) ON DELETE SET NULL;
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_devices_bridge_sn ON sc500_bridge_devices (bridge_id, device_sn);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_devices_site_local_uid_active ON sc500_bridge_devices (site_code, local_uid) WHERE is_active;

CREATE TABLE IF NOT EXISTS sc500_enrollments (
  id BIGSERIAL PRIMARY KEY,
  site_code BIGINT NOT NULL,
  person_id BIGINT,
  user_code INTEGER,
  enrollid INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'resident',
  display_name TEXT,
  totp_secret_enc TEXT,
  valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  valid_to TIMESTAMPTZ,
  max_uses INTEGER,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  revoked_at TIMESTAMPTZ,
  version BIGSERIAL NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_sc500_enrollments_enrollid CHECK (enrollid > 0),
  CONSTRAINT chk_sc500_enrollments_kind CHECK (kind IN ('resident', 'guest')),
  CONSTRAINT chk_sc500_enrollments_revoked CHECK (is_active = (revoked_at IS NULL))
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_enrollments_site_code_fkey' AND conrelid = 'sc500_enrollments'::regclass
  ) THEN
    ALTER TABLE sc500_enrollments ADD CONSTRAINT sc500_enrollments_site_code_fkey FOREIGN KEY (site_code) REFERENCES sites(site_code) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_enrollments_person_id_fkey' AND conrelid = 'sc500_enrollments'::regclass
  ) THEN
    ALTER TABLE sc500_enrollments ADD CONSTRAINT sc500_enrollments_person_id_fkey FOREIGN KEY (person_id) REFERENCES site_people(id) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_enrollments_user_code_fkey' AND conrelid = 'sc500_enrollments'::regclass
  ) THEN
    ALTER TABLE sc500_enrollments ADD CONSTRAINT sc500_enrollments_user_code_fkey FOREIGN KEY (user_code) REFERENCES users(user_code) ON DELETE SET NULL;
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_enrollments_site_enrollid ON sc500_enrollments (site_code, enrollid);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_enrollments_site_person_active ON sc500_enrollments (site_code, person_id) WHERE person_id IS NOT NULL AND is_active;
CREATE INDEX IF NOT EXISTS idx_sc500_enrollments_site_version ON sc500_enrollments (site_code, version);

CREATE TABLE IF NOT EXISTS sc500_bridge_events (
  id BIGSERIAL PRIMARY KEY,
  site_code BIGINT NOT NULL,
  bridge_id BIGINT NOT NULL,
  event_uid TEXT NOT NULL,
  device_sn TEXT NOT NULL,
  door_id BIGINT,
  kind TEXT NOT NULL,
  event_time TIMESTAMPTZ,
  pc_received_at TIMESTAMPTZ,
  enrollid INTEGER,
  user_code INTEGER,
  access SMALLINT NOT NULL DEFAULT 1,
  source TEXT,
  detail JSONB,
  received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_sc500_events_access CHECK (access IN (0, 1))
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_events_site_code_fkey' AND conrelid = 'sc500_bridge_events'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_events ADD CONSTRAINT sc500_bridge_events_site_code_fkey FOREIGN KEY (site_code) REFERENCES sites(site_code) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_events_bridge_id_fkey' AND conrelid = 'sc500_bridge_events'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_events ADD CONSTRAINT sc500_bridge_events_bridge_id_fkey FOREIGN KEY (bridge_id) REFERENCES sc500_bridges(id) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_events_door_id_fkey' AND conrelid = 'sc500_bridge_events'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_events ADD CONSTRAINT sc500_bridge_events_door_id_fkey FOREIGN KEY (door_id) REFERENCES site_doors(id) ON DELETE SET NULL;
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_events_bridge_uid ON sc500_bridge_events (bridge_id, event_uid);
CREATE INDEX IF NOT EXISTS idx_sc500_events_site_received ON sc500_bridge_events (site_code, received_at DESC);

CREATE TABLE IF NOT EXISTS sc500_bridge_commands (
  id BIGSERIAL PRIMARY KEY,
  site_code BIGINT NOT NULL,
  bridge_id BIGINT NOT NULL,
  request_id TEXT NOT NULL,
  action TEXT NOT NULL,
  device_sn TEXT,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'pending',
  expires_at TIMESTAMPTZ NOT NULL,
  picked_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ,
  result JSONB,
  requested_by INTEGER,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT chk_sc500_commands_action CHECK (action IN ('open_door', 'sync_now', 'ping')),
  CONSTRAINT chk_sc500_commands_status CHECK (status IN ('pending', 'running', 'done', 'failed', 'expired'))
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_commands_site_code_fkey' AND conrelid = 'sc500_bridge_commands'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_commands ADD CONSTRAINT sc500_bridge_commands_site_code_fkey FOREIGN KEY (site_code) REFERENCES sites(site_code) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_commands_bridge_id_fkey' AND conrelid = 'sc500_bridge_commands'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_commands ADD CONSTRAINT sc500_bridge_commands_bridge_id_fkey FOREIGN KEY (bridge_id) REFERENCES sc500_bridges(id) ON DELETE CASCADE;
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'sc500_bridge_commands_requested_by_fkey' AND conrelid = 'sc500_bridge_commands'::regclass
  ) THEN
    ALTER TABLE sc500_bridge_commands ADD CONSTRAINT sc500_bridge_commands_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES users(user_code) ON DELETE SET NULL;
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_sc500_commands_bridge_request ON sc500_bridge_commands (bridge_id, request_id);
CREATE INDEX IF NOT EXISTS idx_sc500_commands_pending ON sc500_bridge_commands (bridge_id, status, id);

INSERT INTO platform_modules (module_code, is_active, updated_at)
VALUES ('sc500_access', FALSE, NOW())
ON CONFLICT (module_code) DO NOTHING;
