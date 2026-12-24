"""PyInstaller entry point for the isolated desktop backend."""

import multiprocessing

if __name__ == "__main__":
    # Divert frozen worker/resource-tracker invocations before importing the application.
    multiprocessing.freeze_support()
    from wenyi_desktop.__main__ import main

    main()
