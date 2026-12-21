"""Height terrain filters. Set HELIXSEED_TEST_VERSION to 26.3 or 26.4."""
from pathlib import Path
from sys import argv
from verify_heights import rule, run_scan, VERSION


def verify(exe):
    for seed, x, z, y, cover in [(0,320,144,66,"surface"),(36,240,304,22,"cave"),(5,336,352,32,"buried")]:
        portal=rule("p","ruined_portal",1,f"fixed:{x},{z}")
        assert run_scan(exe,[dict(portal,target_y=y)],seed,1)==[seed]
        for choice in ("surface","cave"):
            got=run_scan(exe,[dict(portal,terrain_cover=choice)],seed,1)
            assert got==([seed] if cover==choice else []),(seed,choice,got)
        print(VERSION,seed,cover,"passed",flush=True)
    town=rule("v","village",terrain_cover="surface",target_y=77)
    linked=rule("p","ruined_portal",terrain_cover="surface",level_with="v",level_tolerance=6)
    assert run_scan(exe,[town,linked],24,1)==[24]
    assert not run_scan(exe,[town,dict(linked,terrain_cover="cave")],24,1)
    print(VERSION,"linked height and cover passed",flush=True)


if __name__=="__main__":
    verify(Path(argv[1] if len(argv)>1 else "native/scanner_native.exe").resolve())
