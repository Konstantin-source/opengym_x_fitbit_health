from datetime import date, timedelta
import json
import random
from sqlmodel import Session, select

from app.db.database import engine, init_db
from app.models.schemas import (
    AiReportEntity,
    AiUsageEntity,
    AudioJobEntity,
    EntryEntity,
    GoalEntity,
    GoalLogEntity,
    InteractionEntity,
    PersonEntity,
    PersonRelationEntity,
    WinEntity,
    WinPhotoEntity,
)


DEMO_GOAL_IDS = {"g_work", "g_uni", "g_gym", "g_social", "g_homelab"}

DEMO_PEOPLE_SIGNATURES = {
    ("Alina", "Mag Matcha und spontane Städtetrips"),
    ("Alex", "Trainingsbuddy, liebt neapolitanische Pizza"),
    ("Max", "Hat im Oktober neuen Job angefangen"),
    ("Lena", "Gemeinsame Uni-Lerngruppe"),
    ("Mama", "Sonntags anrufen"),
    ("Lukas", "Zockt gerne abends eine Runde"),
    ("Dennis", "Teamlead im Büro"),
    ("Jonas", "Wohnt in Köln, lange nicht gesehen"),
}

DEMO_ENTRY_SIGNATURES = {
    ("Starker Gym-Abend & Pizza", "Im Büro lief es heute richtig flüssig. Danach noch ins Gym gegangen und einen neuen Rekord beim Bankdrücken aufgestellt. Abends mit Alex Pizza geholt und viel gelacht."),
    ("Ruhiger Uni-Fokus", "Lange am Schreibtisch gesessen und ein komplettes Kapitel für die Uni fertig bekommen. Abends mit Alina gekocht und früh geschlafen."),
    ("Wenig Schlaf, zäher Tag", "Viel zu spät ins Bett gekommen und den ganzen Tag im Büro müde gewesen. Immerhin kurz mit Mama telefoniert, das tat gut."),
    ("Homelab-Abend & Entspannung", "Endlich mal wieder Zeit fürs Homelab gehabt und den Docker-Stack aufgeräumt. Danach noch eine Runde mit Lukas gezockt."),
    ("Kaffee mit Max", "Nach der Arbeit noch einen Kaffee mit Max getrunken. Er hat erzählt, wie sein Start im neuen Job läuft. Danach kurz joggen gewesen."),
    ("Wochenend-Ausflug mit Alina", "Ausgeschlafen, entspannt gefrühstückt und den ganzen Nachmittag draußen unterwegs gewesen. Handy fast komplett weggelegt."),
    ("Uni-Lernsession mit Lena", "Mit Lena in der Bib gesessen und die Gliederung durchgesprochen. Danach noch kurz am eigenen Projekt weitergebaut."),
}

DEMO_WIN_SIGNATURES = {
    ("100 kg Bankdrücken geknackt", "„Heute einfach die 100 kg sauber weggedrückt!“"),
    ("Literaturkapitel komplett fertig", "„Endlich steht das komplette Kapitel.“"),
    ("Spontaner Städtetrip mit Alina", "„Handy fast komplett aus – beste Entscheidung.“"),
    ("Homelab-Backup automatisiert", "„Endlich kein manuelles Gefummel mehr.“"),
    ("Präsentation im Büro gerockt", "„Lief heute richtig flüssig.“"),
    ("7 Tage am Stück früh geschlafen", "„Merke sofort, wie viel klarer der Kopf ist.“"),
    ("10 km unter 50 Minuten", "„Beine haben sich super leicht angefühlt.“"),
    ("Handyfreien Sonntag durchgezogen", "„Fühlte sich doppelt so lang an wie ein normaler Sonntag.“"),
    ("Großes Familientreffen organisiert", "„Alle haben so viel gelacht.“"),
    ("Ersten Pull-Request im Open-Source-Repo gemerged", "„Wurde ohne Änderungen direkt übernommen!“"),
}


def purge_demo_data(session: Session | None = None) -> dict[str, int]:
    """Surgically removes only the known seeded demo records while preserving any real user data."""
    init_db()
    owns_session = session is None
    if owns_session:
        session = Session(engine)

    removed = {"entries": 0, "goals": 0, "goal_logs": 0, "people": 0, "interactions": 0, "wins": 0}
    try:
        demo_entry_dates: set[str] = set()
        for entry in session.exec(select(EntryEntity)).all():
            if (entry.title, entry.prose) in DEMO_ENTRY_SIGNATURES:
                demo_entry_dates.add(entry.entry_date)
                session.delete(entry)
                removed["entries"] += 1

        demo_person_ids: set[int] = set()
        for person in session.exec(select(PersonEntity)).all():
            if (person.name, person.notes) in DEMO_PEOPLE_SIGNATURES:
                if person.id is not None:
                    demo_person_ids.add(person.id)
                session.delete(person)
                removed["people"] += 1

        demo_goal_ids_found: set[str] = set()
        for goal in session.exec(select(GoalEntity)).all():
            if goal.goal_id in DEMO_GOAL_IDS:
                demo_goal_ids_found.add(goal.goal_id)
                session.delete(goal)
                removed["goals"] += 1

        for gl in session.exec(select(GoalLogEntity)).all():
            if gl.goal_id in demo_goal_ids_found or gl.entry_date in demo_entry_dates:
                session.delete(gl)
                removed["goal_logs"] += 1

        for inter in session.exec(select(InteractionEntity)).all():
            if inter.person_id in demo_person_ids or inter.entry_date in demo_entry_dates:
                session.delete(inter)
                removed["interactions"] += 1

        for win in session.exec(select(WinEntity)).all():
            if (win.title, win.quote) in DEMO_WIN_SIGNATURES:
                for ph in session.exec(select(WinPhotoEntity).where(WinPhotoEntity.win_id == win.id)).all():
                    session.delete(ph)
                session.delete(win)
                removed["wins"] += 1

        if any(removed.values()):
            for rep in session.exec(select(AiReportEntity)).all():
                session.delete(rep)
            session.commit()
        return removed
    finally:
        if owns_session:
            session.close()


def reset_all_data(session: Session | None = None) -> None:
    """Clears all journal database tables and stored media files."""
    from app.media import delete_media_file

    init_db()
    owns_session = session is None
    if owns_session:
        session = Session(engine)

    try:
        for entry in session.exec(select(EntryEntity)).all():
            for clip in json.loads(entry.audio_clips_json or "[]"):
                delete_media_file(clip.get("path", ""))
        for job in session.exec(select(AudioJobEntity)).all():
            delete_media_file(job.audio_path)
        for ph in session.exec(select(WinPhotoEntity)).all():
            delete_media_file(ph.file_path)
            delete_media_file(ph.thumb_path)

        for model in (
            AudioJobEntity,
            WinPhotoEntity,
            WinEntity,
            PersonRelationEntity,
            InteractionEntity,
            PersonEntity,
            GoalLogEntity,
            GoalEntity,
            EntryEntity,
            AiReportEntity,
        ):
            for row in session.exec(select(model)).all():
                session.delete(row)
        session.commit()
    finally:
        if owns_session:
            session.close()


def seed_demo_data(reset: bool = False) -> None:
    init_db()
    with Session(engine) as session:
        if reset:
            for model in (
                WinPhotoEntity,
                WinEntity,
                PersonRelationEntity,
                InteractionEntity,
                PersonEntity,
                GoalLogEntity,
                GoalEntity,
                EntryEntity,
                AiReportEntity,
                AiUsageEntity,
            ):
                for row in session.exec(select(model)).all():
                    session.delete(row)
            session.commit()

        if session.exec(select(GoalEntity)).first():
            return

        # 1. Goals (both hours and count)
        goals = [
            GoalEntity(
                goal_id="g_work",
                title="Hauptberuf",
                emoji="💼",
                color="#38bdf8",
                category="Karriere",
                kind="hours",
                target_per_week=38.0,
                aliases_json=json.dumps(["arbeit", "büro", "office", "homeoffice", "meeting"]),
            ),
            GoalEntity(
                goal_id="g_uni",
                title="Uni & Abschlussarbeit",
                emoji="📚",
                color="#818cf8",
                category="Uni",
                kind="hours",
                target_per_week=10.0,
                aliases_json=json.dumps(["uni", "studium", "lernen", "thesis", "bachelor"]),
                deadline="2027-02-15",
            ),
            GoalEntity(
                goal_id="g_gym",
                title="Gym & Kraftsport",
                emoji="🏋️",
                color="#10b981",
                category="Sport",
                kind="count",
                target_per_week=3.0,
                aliases_json=json.dumps(["gym", "training", "workout", "bankdrücken", "squats", "laufen"]),
            ),
            GoalEntity(
                goal_id="g_social",
                title="Freunde & Zeit zu zweit",
                emoji="🫶",
                color="#f472b6",
                category="Sozial",
                kind="count",
                target_per_week=3.0,
                aliases_json=json.dumps(["freunde", "alina", "kaffee", "abendessen", "telefonieren"]),
            ),
            GoalEntity(
                goal_id="g_homelab",
                title="Homelab & Basteln",
                emoji="🛠️",
                color="#f59e0b",
                category="Projekt",
                kind="hours",
                target_per_week=4.0,
                aliases_json=json.dumps(["homelab", "server", "docker", "coding", "caddy"]),
            ),
        ]
        for g in goals:
            session.add(g)

        # 2. People
        people_specs = [
            ("Alina", ["schatz"], "Partner·in", "#f472b6", "Mag Matcha und spontane Städtetrips", None),
            ("Alex", ["alexander"], "Enge Freunde", "#38bdf8", "Trainingsbuddy, liebt neapolitanische Pizza", 14),
            ("Max", [], "Enge Freunde", "#10b981", "Hat im Oktober neuen Job angefangen", 21),
            ("Lena", [], "Freunde", "#a78bfa", "Gemeinsame Uni-Lerngruppe", 21),
            ("Mama", ["mutti"], "Familie", "#fb7185", "Sonntags anrufen", 10),
            ("Lukas", [], "Freunde", "#f59e0b", "Zockt gerne abends eine Runde", 30),
            ("Dennis", [], "Kolleg·innen", "#64748b", "Teamlead im Büro", None),
            ("Jonas", [], "Freunde", "#2dd4bf", "Wohnt in Köln, lange nicht gesehen", 25),
        ]
        person_objs: dict[str, PersonEntity] = {}
        for name, aliases, circle, color, notes, reconnect in people_specs:
            p = PersonEntity(
                name=name,
                aliases_json=json.dumps(aliases),
                circle=circle,
                color=color,
                notes=notes,
                reconnect_every_days=reconnect,
            )
            session.add(p)
            session.commit()
            session.refresh(p)
            person_objs[name] = p

        # 3. 40 days of realistic entries up to yesterday (so today stays open for capture!)
        today = date.today()
        rng = random.Random(42)
        templates = [
            ("Starker Gym-Abend & Pizza", 8, 8, 7.8, ["stolz", "entspannt"], "Im Büro lief es heute richtig flüssig. Danach noch ins Gym gegangen und einen neuen Rekord beim Bankdrücken aufgestellt. Abends mit Alex Pizza geholt und viel gelacht.", [("g_work", 8.0, None), ("g_gym", None, 1)], [("Alex", "persönlich", "Pizza nach dem Training", 1)]),
            ("Ruhiger Uni-Fokus", 7, 7, 7.5, ["fokussiert", "ruhig"], "Lange am Schreibtisch gesessen und ein komplettes Kapitel für die Uni fertig bekommen. Abends mit Alina gekocht und früh geschlafen.", [("g_work", 7.5, None), ("g_uni", 2.0, None), ("g_social", None, 1)], [("Alina", "persönlich", "Gemeinsam gekocht", 1)]),
            ("Wenig Schlaf, zäher Tag", 4, 4, 5.5, ["müde", "gestresst"], "Viel zu spät ins Bett gekommen und den ganzen Tag im Büro müde gewesen. Immerhin kurz mit Mama telefoniert, das tat gut.", [("g_work", 8.5, None)], [("Mama", "Call", "Kurzes Telefonat am Abend", 1)]),
            ("Homelab-Abend & Entspannung", 8, 7, 8.0, ["zufrieden", "neugierig"], "Endlich mal wieder Zeit fürs Homelab gehabt und den Docker-Stack aufgeräumt. Danach noch eine Runde mit Lukas gezockt.", [("g_homelab", 2.5, None), ("g_social", None, 1)], [("Lukas", "Call", "Abends zusammen gezockt", 1)]),
            ("Kaffee mit Max", 8, 8, 7.5, ["verbunden", "froh"], "Nach der Arbeit noch einen Kaffee mit Max getrunken. Er hat erzählt, wie sein Start im neuen Job läuft. Danach kurz joggen gewesen.", [("g_work", 7.5, None), ("g_gym", None, 1), ("g_social", None, 1)], [("Max", "persönlich", "Kaffee & Job-Update", 1)]),
            ("Wochenend-Ausflug mit Alina", 9, 9, 8.5, ["glücklich", "energiegeladen"], "Ausgeschlafen, entspannt gefrühstückt und den ganzen Nachmittag draußen unterwegs gewesen. Handy fast komplett weggelegt.", [("g_social", None, 1)], [("Alina", "persönlich", "Nachmittag draußen", 1)]),
            ("Uni-Lernsession mit Lena", 7, 6, 7.0, ["produktiv"], "Mit Lena in der Bib gesessen und die Gliederung durchgesprochen. Danach noch kurz am eigenen Projekt weitergebaut.", [("g_uni", 3.5, None), ("g_homelab", 1.5, None)], [("Lena", "persönlich", "Gliederung in der Bib besprochen", 1)]),
        ]

        for offset in range(42, 0, -1):
            # Leave a few realistic gaps so it feels organic
            if offset in (37, 29, 18, 9):
                continue
            d = today - timedelta(days=offset)
            d_str = d.isoformat()
            is_weekend = d.weekday() >= 5
            if is_weekend:
                tpl = templates[5] if offset % 2 == 0 else templates[3]
            else:
                tpl = templates[(offset + d.weekday()) % len(templates)]

            title, mood, energy, sleep, emotions, prose, g_logs, inters = tpl
            mood = max(2, min(10, mood + rng.choice([-1, 0, 0, 1])))

            session.add(
                EntryEntity(
                    entry_date=d_str,
                    raw_transcript=prose,
                    prose=prose,
                    title=title,
                    mood=mood,
                    energy=energy,
                    sleep_hours=sleep,
                    emotions_json=json.dumps(emotions, ensure_ascii=False),
                    highlights_json=json.dumps([title], ensure_ascii=False),
                    lowlights_json=json.dumps(["Wenig Schlaf"] if mood <= 5 else [], ensure_ascii=False),
                    status="confirmed",
                )
            )
            for gid, hrs, cnt in g_logs:
                if is_weekend and gid == "g_work":
                    continue
                session.add(GoalLogEntity(entry_date=d_str, goal_id=gid, hours=hrs, count=cnt))
            for pname, kind, summary, vibe in inters:
                # Keep Jonas deliberately overdue (>30 days ago) for the Reconnect Radar!
                if pname == "Max" and offset < 25:
                    continue
                p_obj = person_objs.get(pname)
                if p_obj and p_obj.id is not None:
                    session.add(
                        InteractionEntity(
                            entry_date=d_str,
                            person_id=p_obj.id,
                            kind=kind,
                            summary=summary,
                            vibe=vibe,
                        )
                    )

        # Make sure Jonas had a contact 35 days ago so Reconnect Radar highlights him
        jonas = person_objs["Jonas"]
        if jonas.id is not None:
            session.add(
                InteractionEntity(
                    entry_date=(today - timedelta(days=35)).isoformat(),
                    person_id=jonas.id,
                    kind="Nachricht",
                    summary="Kurz wegen Köln-Besuch geschrieben",
                    vibe=1,
                )
            )

        # 4. Pinboard Wins (12 diverse wins)
        win_specs = [
            (today - timedelta(days=2), "100 kg Bankdrücken geknackt", "Nach Monaten konsequentem Training endlich sauber gedrückt.", "Sport", "big", "🏋️", "emerald", "g_gym", ["Alex"], "„Heute einfach die 100 kg sauber weggedrückt!“", True),
            (today - timedelta(days=5), "Literaturkapitel komplett fertig", "Alle 18 Seiten stehen und fühlen sich rund an.", "Uni", "medium", "📚", "violet", "g_uni", ["Lena"], "„Endlich steht das komplette Kapitel.“", True),
            (today - timedelta(days=8), "Spontaner Städtetrip mit Alina", "Perfektes Wetter, kein Stress, bestes Essen.", "Sozial", "big", "🫶", "rose", "g_social", ["Alina"], "„Handy fast komplett aus – beste Entscheidung.“", True),
            (today - timedelta(days=12), "Homelab-Backup automatisiert", "Läuft jetzt jede Nacht sauber durch.", "Projekt", "small", "🛠️", "sky", "g_homelab", [], "„Endlich kein manuelles Gefummel mehr.“", False),
            (today - timedelta(days=15), "Präsentation im Büro gerockt", "Sehr gutes Feedback vom ganzen Team bekommen.", "Karriere", "medium", "💼", "sky", "g_work", ["Dennis"], "„Lief heute richtig flüssig.“", False),
            (today - timedelta(days=20), "7 Tage am Stück früh geschlafen", "Jeden Abend vor 22:30 im Bett gewesen.", "Gesundheit", "medium", "😴", "emerald", None, [], "„Merke sofort, wie viel klarer der Kopf ist.“", False),
            (today - timedelta(days=24), "10 km unter 50 Minuten", "Lockere Pace gehalten und am Ende angezogen.", "Sport", "medium", "🏃", "amber", "g_gym", [], "„Beine haben sich super leicht angefühlt.“", False),
            (today - timedelta(days=28), "Handyfreien Sonntag durchgezogen", "Den ganzen Tag gelesen, gekocht und spazieren gewesen.", "Persönlich", "small", "📵", "amber", None, ["Alina"], "„Fühlte sich doppelt so lang an wie ein normaler Sonntag.“", False),
            (today - timedelta(days=33), "Großes Familientreffen organisiert", "Alle unter einen Hut bekommen und es war richtig harmonisch.", "Sozial", "big", "🍽️", "rose", "g_social", ["Mama"], "„Alle haben so viel gelacht.“", True),
            (today - timedelta(days=38), "Ersten Pull-Request im Open-Source-Repo gemerged", "Schönes Gefühl, etwas Nützliches beigetragen zu haben.", "Projekt", "medium", "🚀", "violet", "g_homelab", [], "„Wurde ohne Änderungen direkt übernommen!“", False),
        ]
        for w_date, title, desc, cat, size, emoji, color, gid, p_names, quote, fav in win_specs:
            p_ids = [person_objs[n].id for n in p_names if n in person_objs and person_objs[n].id is not None]
            session.add(
                WinEntity(
                    win_date=w_date.isoformat(),
                    title=title,
                    description=desc,
                    category=cat,
                    size=size,
                    emoji=emoji,
                    color=color,
                    goal_id=gid,
                    person_ids_json=json.dumps(p_ids),
                    source="ai",
                    quote=quote,
                    pinned=True,
                    is_favorite=fav,
                )
            )

        session.commit()


if __name__ == "__main__":
    seed_demo_data(reset=True)
    print("Seed data created successfully.")
