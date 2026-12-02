"""Dang ky Processing provider + bang duyet nhan cho plugin SPOT6."""

from qgis.core import Qgis, QgsApplication, QgsMessageLog
from qgis.PyQt.QtWidgets import QAction

from .core import install_identity
from .provider import Spot6CageProvider

MENU = install_identity.MENU_NAME


class Spot6CageDetectionPlugin:
    def __init__(self, iface):
        self.iface = iface
        # Giu reference Python, neu khong sip se GC provider -> mat nhom trong Toolbox.
        self.provider = None
        self.quick_action = None
        self.health_action = None

    def initProcessing(self):
        """Register the provider during QGIS' Processing startup phase."""
        if self.provider is not None:
            return
        provider = Spot6CageProvider()
        if QgsApplication.processingRegistry().addProvider(provider):
            self.provider = provider

    def initGui(self):
        self.initProcessing()

        from .core import env, release_contract

        if env.release_edition() in (
            release_contract.EDITION_AI,
            release_contract.EDITION_DEVELOPMENT,
        ):
            self.quick_action = QAction("Chạy nhanh SPOT6", self.iface.mainWindow())
            self.quick_action.triggered.connect(self._quick_run)
            self.iface.addPluginToMenu(MENU, self.quick_action)
            self.iface.addToolBarIcon(self.quick_action)

        self.health_action = QAction("Sức khỏe & Sửa chữa", self.iface.mainWindow())
        self.health_action.triggered.connect(self._show_health)
        self.iface.addPluginToMenu(MENU, self.health_action)
        self._check_release_health(interactive=False)

    def _check_release_health(self, interactive):
        from .core import env, health

        # Source trees are useful for development and do not contain a package manifest.
        if not env.installed_release_present():
            return True
        try:
            report = health.check_and_repair(env.tool_data_dir(), env.plugin_dir())
        except health.HealthError as exc:
            QgsMessageLog.logMessage(str(exc), "SPOT6", Qgis.Critical)
            if interactive:
                self.iface.messageBar().pushMessage("SPOT6", str(exc), level=Qgis.Critical)
            return False
        if report.status != "HEALTHY" or interactive:
            message = f"Release {report.release_id}: {report.status}"
            if report.repaired:
                message += " — đã khôi phục " + ", ".join(report.repaired)
            if report.restart_required:
                message += ". Hãy khởi động lại QGIS để nạp plugin đã sửa."
            self.iface.messageBar().pushMessage(
                "SPOT6",
                message,
                level=Qgis.Warning if report.restart_required else Qgis.Info,
                duration=0 if report.restart_required else 8,
            )
        return not report.restart_required

    def _show_health(self):
        self._check_release_health(interactive=True)

    def _quick_run(self):
        if not self._check_release_health(interactive=True):
            return
        try:
            from qgis.processing import execAlgorithmDialog

            execAlgorithmDialog(f"{install_identity.PROVIDER_ID}:quick_run")
        except Exception as exc:
            QgsMessageLog.logMessage(f"Khong mo duoc Chay nhanh: {exc}", "SPOT6", Qgis.Critical)
            self.iface.messageBar().pushMessage(
                "SPOT6", f"Khong mo duoc Chay nhanh: {exc}", level=Qgis.Critical
            )

    def unload(self):
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.quick_action is not None:
            self.iface.removePluginMenu(MENU, self.quick_action)
            self.iface.removeToolBarIcon(self.quick_action)
            self.quick_action = None
        if self.health_action is not None:
            self.iface.removePluginMenu(MENU, self.health_action)
            self.health_action = None
