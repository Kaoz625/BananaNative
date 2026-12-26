"""Grand Prix board. All coordinates and statistics come from race.c."""

BUILD = "F5D2AABBE31E639E38132F8D23AA5E3D"
SOURCE = "race.c"


def panel():
    gold, red, navy, slate = "#ffda49", "#ff512e", "#102954", "#ffffff"
    actions = {"board": dict(kind="page", page="board"), "map": dict(kind="page", page="map")}
    pages = []
    for page in ("map", "board"):
        widgets = []
        pages.append(dict(id=page, widgets=widgets))

        def box(x, y, w, h, bg, **kw):
            widgets.append(dict(type="rect", rect=[x, y, w, h], bg=bg, **kw))

        def label(x, y, w, h, text, size, color="#ffffff", **kw):
            kind = "value" if "bind" in kw else "label"
            widgets.append(dict(type=kind, rect=[x, y, w, h], text=text, text_scale=size, color=color, **kw))

        waiting = dict(hide_bind="live", hide_eq=1)
        widgets.append(dict(type="image", rect=[0, -80, 1240, 1240], src="module:loading", **waiting))
        widgets.append(dict(type="image", rect=[120, 224, 1000, 475], src="module:logo", **waiting))
        label(350, 808, 540, 102, "Waiting for grid", 5.6, navy, bg=gold, pill=True, **waiting)
        widgets.append(dict(type="image", rect=[28, 8, 246, 117], src="module:logo", need_bind="live"))
        label(310, 18, 464, 90, "Race map" if page == "map" else "Standings", 6.4, align="left", need_bind="live")
        toggle = "board" if page == "map" else "map"
        label(844, 21, 360, 84, "Standings  ›" if page == "map" else "Race map  ›",
              4.9, navy, bg=gold, pill=True, on_tap=toggle, need_bind="live")
        if page == "map":
            box(31, 135, 910, 910, navy, need_bind="live")
            box(36, 140, 900, 900, "#f5f9fe", need_bind="live", on_tap=toggle)
            for size in (800, 640, 480):
                widgets.append(dict(type="image", rect=[486-size//2, 590-size//2, size, size],
                                    src_bind="course", hide_bind="mapSize", keep_min=size, keep_max=size))
            box(474, 578, 24, 24, "#0b8dce", pill=True, repeat=512, need_bind="path{i}",
                x_bind="tx{i}", y_bind="ty{i}")
            for j in range(23, 0, -1):
                box(470, 574, 32, 32, navy, pill=True, need_bind="live", x_bind=f"x{j}", y_bind=f"y{j}")
                box(474, 578, 24, 24, "#dfebff", pill=True, need_bind="live", x_bind=f"x{j}", y_bind=f"y{j}")
            for x_key, y_key, color, letter in [("leadX0", "leadY0", red, "1"), ("x0", "y0", gold, "Y")]:
                binds = dict(x_bind=x_key, y_bind=y_key)
                box(452, 556, 68, 68, navy, pill=True, need_bind="live", **binds)
                label(457, 561, 58, 58, letter, 4, navy, bg=color, pill=True, need_bind="live", **binds)
            box(960, 140, 244, 900, "#1c3c68", need_bind="live")
            for y, title, field, size in [(172, "POSITION", "position", 15),
                                          (416, "GRID", "grid", 8), (602, "PLACES ±", "places", 8)]:
                label(973, y, 218, 58, title, 3.7, "#b0c2db", need_bind="live")
                label(973, y+64, 218, 144 if field == "position" else 86, "", size,
                      gold if field == "position" else "#ffffff", bind=field, need_bind="live")
            box(995, 807, 174, 3, "#354967", need_bind="live")
            for y, name, color in [(844, "● You", gold), (922, "● Leader", red)]:
                label(991, y, 190, 70, name, 4.1, color, align="left", need_bind="live")
        else:
            for j in range(24):
                x, y = 36 + (j//8)*396, 140 + (j%8)*114
                box(x, y, 376, 102, "#edf5ff" if j % 2 else slate, need_bind="live")
                box(x, y, 94, 102, gold if j == 0 else navy, need_bind="live")
                label(x+12, y, 80, 102, str(j+1), 4.5, navy if j == 0 else "#ffffff", need_bind="live")
                label(x+98, y, 266, 102, "", 4.9, navy, bind_text=f"row{j}", need_bind="live")
                label(x+98, y+11, 266, 80, "YOU", 4.7, navy, bg=gold, pill=True, need_bind=f"me{j}")
    return dict(canvas_w=1240, canvas_h=1080, background=navy, actions=actions, pages=pages)
