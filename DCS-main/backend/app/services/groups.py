"""Placement groupé des passagers d'un même dossier (PNR)."""


def _row_letters(seat_map: dict, row: int) -> list[str]:
    return sorted(k[-1] for k in seat_map if int(k[:-1]) == row)


def suggest_block(seat_map: dict, n: int, cabin: str, avoid_exit: bool = True) -> tuple[list[str], str]:
    """Propose n sièges libres côte à côte dans la cabine, du plus groupé au moins groupé :
    SIDE (contigus du même côté de l'allée) > ROW (même rang) > ADJACENT_ROWS (deux rangs qui se suivent)
    > SPLIT (au plus près). Rangs d'issue de secours évités (enfants, éligibilité non vérifiée)."""
    def ok(sid: str) -> bool:
        s = seat_map[sid]
        return s["status"] == "AVAILABLE" and s.get("cabin", "Y") == cabin and not (avoid_exit and s.get("exit_row"))

    rows = sorted({int(k[:-1]) for k in seat_map if seat_map[k].get("cabin", "Y") == cabin})
    free_by_row = {r: [f"{r}{l}" for l in _row_letters(seat_map, r) if ok(f"{r}{l}")] for r in rows}
    if n <= 0:
        return [], "SIDE"

    def runs(row: int) -> list[list[str]]:
        """Suites de sièges libres contigus, sans traverser l'allée."""
        letters = _row_letters(seat_map, row)
        aisle = seat_map[f"{row}{letters[0]}"].get("aisle_after", "C")
        out, cur = [], []
        for l in letters:
            sid = f"{row}{l}"
            if ok(sid):
                cur.append(sid)
            else:
                if cur:
                    out.append(cur)
                cur = []
            if l == aisle and cur:  # l'allée coupe la suite
                out.append(cur)
                cur = []
        if cur:
            out.append(cur)
        return out

    for r in rows:                                   # 1. même côté de l'allée
        for run in runs(r):
            if len(run) >= n:
                return run[:n], "SIDE"
    for r in rows:                                   # 2. même rang
        if len(free_by_row[r]) >= n:
            return free_by_row[r][:n], "ROW"
    for a, b in zip(rows, rows[1:]):                 # 3. deux rangs consécutifs
        if b == a + 1 and len(free_by_row[a]) + len(free_by_row[b]) >= n:
            return (free_by_row[a] + free_by_row[b])[:n], "ADJACENT_ROWS"
    every = [s for r in rows for s in free_by_row[r]]  # 4. au plus près, de l'avant vers l'arrière
    return (every[:n], "SPLIT") if len(every) >= n else ([], "NONE")
