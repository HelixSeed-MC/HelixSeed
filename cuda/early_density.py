"""Lower the 26.1/26.2 vanilla density graph to a CUDA corner function.
The existing block kernels supply the blended noise and per-axis octaves.
"""


def spline_root(expr):
    if isinstance(expr, dict):
        if expr.get("type") == "minecraft:spline":
            return expr["spline"]
        for child in expr.values():
            result = spline_root(child)
            if result is not None:
                return result


def corners(data):
    definitions = data["density"]
    scales = {}
    code = []
    memo = {}

    def emit(a):
        if isinstance(a, (int, float)):
            return str(float(a))
        if isinstance(a, str):
            name = a.removeprefix("minecraft:")
            if name in memo:
                return memo[name]
            return emit(definitions[name])
        key = str(a)
        if key in memo:
            return memo[key]
        op = a["type"].removeprefix("minecraft:")
        if op in ("cache", "blend_density"):
            return emit(a["input"])
        if op in ("add", "mul", "min", "max"):
            x, y = emit(a["left"]), emit(a["right"])
            if op in ("min", "max"):
                expr = f"f{op}({x},{y})"
            else:
                expr = x + (" + " if op == "add" else " * ") + y
        elif op == "clamp":
            expr = f"fmax({emit(a['min'])},fmin({emit(a['max'])},{emit(a['input'])}))"
        elif op == "gradient":
            assert a["axis"] == "y"
            l, h = a["from_coordinate"], a["to_coordinate"]
            v, w = a["from_value"], a["to_value"]
            expr = f"({v})+fmin(1.,fmax(0.,(y-({l}))/{float(h - l)})) * ({w}-({v}))"
        elif op in ("abs", "square", "cube", "quarter_negative"):
            x = emit(a["input"])
            expr = {
                "abs": f"fabs({x})",
                "square": f"{x}*{x}",
                "cube": f"{x}*{x}*{x}",
                "quarter_negative": f"{x}<0?{x}*.25:{x}",
            }[op]
        elif op == "noise":
            name = a["noise"].removeprefix("minecraft:")
            u, w = a["xz_scale"], a["y_scale"]
            assert scales.setdefault(name, (u, w)) == (u, w)
            expr = f"terrainNoise<Stride,N_{name}>(p,terms,x,y,z)"
        elif op == "range_choice":
            x = emit(a["input"])
            expr = f"{x}>={a['min_inclusive']} && {x}<{a['max_exclusive']} ? {emit(a['when_in_range'])} : {emit(a['when_out_of_range'])}"
        elif op in ("weird_scaled_sampler", "interval_select"):
            x = emit(a["input"])
            if op == "weird_scaled_sampler":
                name = a["noise"].removeprefix("minecraft:")
                if a["rarity_value_mapper"] == "type_1":
                    cuts, weights = [-0.5, 0, 0.5], [0.75, 1, 1.5, 2]
                else:
                    assert a["rarity_value_mapper"] == "type_2"
                    cuts, weights = [-0.75, -0.5, 0.5, 0.75], [0.5, 0.75, 1, 2, 3]
            else:
                cuts = a["thresholds"]
                weights = [e["left"] for e in a["functions"]]
                name = a["functions"][0]["right"]["noise"].removeprefix("minecraft:")
                for e in a["functions"]:
                    assert (
                        e["right"]["noise"] == "minecraft:" + name
                        and e["right"]["xz_scale"] == e["right"]["y_scale"] == 1 / e["left"]
                    )
            weight = "".join(f"{x}<{cut}?{float(w)}:" for cut, w in zip(cuts, weights)) + str(
                float(weights[-1])
            )
            var = "w" + str(len(code))
            code.append(f"const double {var}={weight};")
            coord = ",".join(
                f"{c}/{var}" if op == "weird_scaled_sampler" else f"{c}*(1./{var})" for c in "xyz"
            )
            expr = f"stack(p,N_{name},{coord})*{var}"
            if op == "weird_scaled_sampler":
                expr = f"fabs({expr})"
        else:
            raise ValueError(op)
        var = "d" + str(len(code))
        code.append(f"const double {var}={expr};")
        memo[key] = var
        return var

    memo.update(
        {
            "overworld/factor": "double(col.factor)",
            "overworld/offset": "double(col.offset)",
            "overworld/base_3d_noise": "blend",
            "y": "double(y)",
        }
    )
    # The column kernel evaluates jaggedness with the same XZ-only sampler.
    sloped = definitions["overworld/sloped_cheese"]
    jag = sloped["left"]["right"]["input"]["left"]["right"]
    memo[str(jag)] = "double(col.jagged)"
    final = data["dimensions"]["overworld"]["noise_router"]["final_density"]
    assert final["type"] == "minecraft:min" and final["right"] == "minecraft:overworld/caves/noodle"
    grid = final["left"]["input"]
    # 26.1 applies the linear scale outside the interpolator.
    if grid["type"] == "minecraft:mul":
        assert grid["left"] == 0.64 and data["profile"] == "26.1"
        grid = grid["right"]
    assert grid["type"] == "minecraft:interpolated" and (grid["cell_size_xz"], grid["cell_size_y"]) == (
        4,
        8,
    )
    density = emit(grid["input"])
    noodle = definitions["overworld/caves/noodle"]

    def interpolated(d):
        if isinstance(d, dict):
            if d.get("type") == "minecraft:interpolated":
                yield emit(d["input"])
            else:
                for v in d.values():
                    yield from interpolated(v)

    vals = list(interpolated(noodle))
    assert len(vals) == 4
    code.append("return {" + ",".join(f"float({s})" for s in [density] + vals) + "};")
    scale = "".join(f"case N_{k}: return {{{u},{v}}};\n" for k, (u, v) in scales.items())
    return scale, "\n    ".join(code)
