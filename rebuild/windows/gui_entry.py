import sys
if '--self-test' in sys.argv:
    from rebuild.windows.self_test import main
    main()
else:
    from rebuild.__main__ import main
    main()
