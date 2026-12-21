"""Run against the packaged scanner using vanilla points from seed 24."""
from verify_heights import Path, argv, rule, run_scan, VERSION


def metric(name, lo=None, hi=None, ref=None):
    fields = dict(metric=name, min=lo, max=hi, reference=ref)
    return {k:v for k,v in fields.items() if v is not None}


def verify(exe):
    def hits(*rules):
        return run_scan(exe, list(rules), 24, 1)
    village = rule("v", "village")
    other = rule("b", "village", point_rules=[metric("start_chunks", 1, None, "v")])
    assert hits(village, other) == [24]
    assert not hits(dict(village,within=dict(anchor="fixed:128,-224",radius=1)),
                    dict(other,within=dict(anchor="fixed:128,-224",radius=1)))
    print("Distinct starts passed",flush=True)
    # Plains town center (132,77,-219), portal chest (16,71,258).
    portal = rule("p","ruined_portal")
    checks = [
        metric("x",132,132), metric("z",-219,-219), metric("y",77,77),
        metric("chunk_x",4,4), metric("chunk_z",5,5), metric("edge",4,4),
        metric("direction",0,0,"p"),metric("x",116,116,"p"),metric("y",6,6,"p"),
        metric("z",-477,-477,"p"),metric("abs_x",116,116,"p"),
        metric("abs_y",6,6,"p"),metric("abs_z",477,477,"p"),
        metric("horizontal",490,491,"p"),metric("spatial",490,491,"p"),
        metric("taxicab",593,593,"p"),metric("square",477,477,"p")]
    v = dict(village,point_rules=checks,level_with="p",level_tolerance=6)
    assert hits(v,portal)==[24]
    assert hits(portal,v)==[24]
    assert not hits(dict(v,level_tolerance=5),portal)
    assert not hits(dict(v,point_rules=checks+[metric("horizontal",None,490,"p")]),portal)
    assert not hits(dict(v,point_rules=[metric("y",77,77),metric("horizontal",None,130,"p")]),portal)
    found = run_scan(exe,[v,portal],24,1,inspect=True)
    assert {t["id"]:t["point"]["y"] for t in found}=={"v":77,"p":71}
    print(VERSION,"point metrics, order, bounds, height and inspection passed",flush=True)
    if VERSION == "26.4":
        # Exact results from the local 26.4 client. A tall snowy taiga
        # tent has a different center than the standard eight-layer tent.
        camp = rule("c","abandoned_camp",1,"fixed:48,-464")
        for y in (115,116):
            found = run_scan(exe,[dict(camp,target_y=y)],51564531119977,1)
            assert found == ([51564531119977] if y==116 else []), found
        trial = rule("t","trial_chambers",64,point_rules=[metric("y",-25,-20)])
        found = run_scan(exe,[trial],51564531114735,1,inspect=True)
        assert [s["point"] for s in found] == [dict(x=57,y=-23,z=23,kind="first_piece")], found
        town = rule("v","village",96)
        trial = rule("t","trial_chambers",64,point_rules=[metric("horizontal",0,3,"v")])
        found = run_scan(exe,[town,trial],51564531408649,1,inspect=True)
        assert {s["id"]:s["point"] for s in found} == {
            "v":dict(x=43,y=69,z=27,kind="town_center"),
            "t":dict(x=41,y=-27,z=25,kind="first_piece")}, found
        assert not run_scan(exe,[town,dict(trial,point_rules=[metric("horizontal",0,2,"v")])],51564531408649,1)
        print("Camp height and trial chamber coordinates passed", flush=True)
        # Fortress (43,55,59) scales to (344,472), 391.64 blocks from the chest.
        nether = rule("b","nether_complex",1,"fixed:32,48",dimension="nether")
        assert hits(dict(nether,point_rules=[metric("portal",391,392,"p")]),portal)==[24]
        assert not hits(nether,dict(portal,point_rules=[metric("portal",None,391,"b")]))
        print("Nether scaling passed",flush=True)


if __name__=="__main__":
    verify(Path(argv[1] if len(argv)>1 else "native/scanner_native.exe").resolve())
