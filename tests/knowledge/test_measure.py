from smart_immigration.knowledge import qa
from smart_immigration.knowledge.measure import measure_controller, report
from smart_immigration.knowledge.retrieval import load_chunks


def test_controller_stops_damaged_sentences_and_keeps_true_ones():
    caught, false_alarms = measure_controller(load_chunks())
    assert false_alarms[0] == 0 and false_alarms[1] > 300
    assert len(caught) == 5 and all(good / total >= 0.9 for good, total in caught.values())


def test_report_has_every_table_and_leaves_the_threshold_unchanged():
    before = qa.MIN_IDEAS
    text = report()
    assert qa.MIN_IDEAS == before and f"{before} (choisi)" in text
    assert all(title in text for title in ("Recherche et abstention", "Choix du seuil", "Contrôleur"))
