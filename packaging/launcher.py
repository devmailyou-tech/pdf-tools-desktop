"""Point d'entrée de l'exécutable : interface graphique, ou ligne de commande avec --cli."""
import sys


def _attach_windows_console() -> None:
    """Un .exe « fenêtré » n'a pas de console : en mode --cli, on se rattache à celle de l'appelant
    (cmd / PowerShell) pour que les résultats s'affichent."""
    if not sys.platform.startswith("win"):
        return
    import ctypes

    if ctypes.windll.kernel32.AttachConsole(-1):  # -1 = console du processus parent
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        print()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        _attach_windows_console()
        from pdf_tools.cli import main as cli_main
        sys.exit(cli_main(sys.argv[2:]))
    from pdf_tools.ui.app import main
    sys.exit(main())
