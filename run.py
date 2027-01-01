import sys

if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--cramer-preferences":
        from majestic.persistence import preference_worker
        raise SystemExit(preference_worker(*sys.argv[2:]))

    from majestic.app import main
    raise SystemExit(main())
