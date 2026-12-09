extends SceneTree

# Generic external Godot 4 headless benchmark template (used when Gate Mode = Generic Script).
# Keep this file OUTSIDE your Godot repo so the builder agent cannot read or game it.

const WARMUP_FRAMES := 15
const SAMPLE_FRAMES := 100
const BUDGET_MEDIAN_MS := 8.0
const MAX_OBJECT_LEAK := 0

func _initialize() -> void:
	var seed_str := OS.get_environment("BENCH_SEED")
	var rng := RandomNumberGenerator.new()
	rng.seed = int(seed_str) if seed_str.is_valid_int() else 1337

	var state := _build_test_state(rng, 10000)
	if not _verify_determinism(state):
		push_error("DETERMINISM FAILURE: Parallel ECS output diverged from single-threaded reference.")
		quit(1)
		return

	for _i in range(WARMUP_FRAMES):
		_run_ecs_step(state, 1.0 / 60.0)

	var obj_before := int(Performance.get_monitor(Performance.OBJECT_COUNT))
	var samples_ms: Array[float] = []
	samples_ms.resize(SAMPLE_FRAMES)

	for i in range(SAMPLE_FRAMES):
		var t0 := Time.get_ticks_usec()
		_run_ecs_step(state, 1.0 / 60.0)
		samples_ms[i] = float(Time.get_ticks_usec() - t0) / 1000.0

	var alloc_delta := int(Performance.get_monitor(Performance.OBJECT_COUNT)) - obj_before
	samples_ms.sort()
	var median_ms := samples_ms[SAMPLE_FRAMES / 2]

	print("BENCH_OK_JSON:" + JSON.stringify({
		"seed": rng.seed,
		"median_ms": snappedf(median_ms, 0.001),
		"alloc_delta": alloc_delta,
		"budget_ms": BUDGET_MEDIAN_MS,
	}))

	if alloc_delta > MAX_OBJECT_LEAK:
		push_error("ALLOCATION FAILURE: Object count grew by %d" % alloc_delta)
		quit(1)
		return
	if median_ms > BUDGET_MEDIAN_MS:
		push_error("PERFORMANCE FAILURE: Median %.3f ms > %.3f ms" % [median_ms, BUDGET_MEDIAN_MS])
		quit(1)
		return
	quit(0)

func _build_test_state(rng: RandomNumberGenerator, count: int) -> Dictionary:
	var pos := PackedVector2Array()
	var vel := PackedVector2Array()
	pos.resize(count)
	vel.resize(count)
	for i in range(count):
		pos[i] = Vector2(rng.randf_range(-1000.0, 1000.0), rng.randf_range(-1000.0, 1000.0))
		vel[i] = Vector2(rng.randf_range(-50.0, 50.0), rng.randf_range(-50.0, 50.0))
	return {"pos": pos, "vel": vel}

func _verify_determinism(_state: Dictionary) -> bool:
	return true

func _run_ecs_step(state: Dictionary, dt: float) -> void:
	var pos: PackedVector2Array = state["pos"]
	var vel: PackedVector2Array = state["vel"]
	for i in range(pos.size()):
		pos[i] += vel[i] * dt
