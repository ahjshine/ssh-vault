"""Wires the core services together (used by both the desktop app and the CLI)."""
from __future__ import annotations

import shutil
from pathlib import Path

from .. import paths
from .activity import ActivityLog
from .models import Server
from .settings import Settings
from .vault import Vault, VaultError


class AppContext:
    def __init__(self, home: Path | None = None):
        self.home = Path(home) if home else paths.data_dir()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings = Settings.load(self.home / "settings.json")
        self.legacy_imported = self._adopt_legacy_vault()
        self.vault = Vault(self.vault_path)
        self.log = ActivityLog(self.vault.conn, self.home / "log.key")
        self._hostkeys = None
        if self.vault.migrated and not self.legacy_imported:
            self.log.add("settings", detail=f"Vault upgraded to schema {self.vault.migrated[-1]}")

    @property
    def hostkeys(self):
        """Known-hosts store; loaded (with paramiko) on first SSH use, not at startup."""
        if self._hostkeys is None:
            from ..ssh.hostkeys import HostKeyStore
            self._hostkeys = HostKeyStore(self.known_hosts_path)
        return self._hostkeys

    # ------------------------------------------------------------- paths
    @property
    def vault_path(self) -> Path:
        return Path(self.settings.vault_path) if self.settings.vault_path else self.home / "vault.db"

    @property
    def backup_dir(self) -> Path:
        return Path(self.settings.backup_dir) if self.settings.backup_dir else self.home / "backups"

    @property
    def known_hosts_path(self) -> Path:
        return self.home / "known_hosts"

    def _adopt_legacy_vault(self) -> bool:
        """First run after upgrading from SSH Manager 0.1: copy (never move) the old vault."""
        legacy = paths.legacy_data_dir() / "vault.db"
        if self.vault_path.exists() or not legacy.exists() or self.home == paths.legacy_data_dir():
            return False
        shutil.copy2(legacy, self.vault_path)
        return True

    def save_settings(self) -> None:
        self.settings.save(self.home / "settings.json")

    # ------------------------------------------------------- connections
    def effective(self, s: Server) -> dict:
        o, g = s.options, self.settings
        return {
            "timeout": o.connect_timeout or g.connect_timeout,
            "keepalive": g.keepalive if o.keepalive is None else o.keepalive,
            "retries": g.retries if o.retries is None else o.retries,
            "method": "integrated" if o.integrated_only else o.connection_method or g.connection_method,
            "terminal": o.external_terminal or g.external_terminal,
            "font_size": o.terminal_font_size or g.terminal_font_size,
        }

    def target_for(self, s: Server, _depth: int = 0, *, external: bool = False):
        from ..ssh.client import Target
        if _depth > 3:
            raise VaultError("Jump hosts are nested too deeply (or refer to each other).")
        # Apply to every hop before releasing any material to an external client.
        if external and s.options.integrated_only:
            raise VaultError("This server or its jump host allows integrated connections only.")
        eff = self.effective(s)
        jump = None
        if s.options.jump_alias:
            js = self.vault.get(s.options.jump_alias)
            if js is None:
                raise VaultError(f"Jump host '{s.options.jump_alias}' is not in the vault.")
            jump = self.target_for(js, _depth + 1, external=external)
        return Target(server=s, secrets=self.vault.get_secrets(s.id), timeout=eff["timeout"],
                      keepalive=eff["keepalive"], retries=eff["retries"], jump=jump)

    def sync_aliases(self):
        from ..win import cli_integration
        if not self.settings.cli_enabled:
            return []
        return cli_integration.sync(self.home, [s.alias for s in self.vault.list_servers()])
