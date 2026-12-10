from backend.app.services.pdf import build_filename_base, sanitize_filename_part


def test_sanitize_filename_part_removes_unsafe_characters():
    assert sanitize_filename_part("Tarun Kumar") == "Tarun_Kumar"
    assert (
        sanitize_filename_part("Java Developer / Backend") == "Java_Developer_Backend"
    )
    assert sanitize_filename_part("Meta: Platforms?") == "Meta_Platforms"


def test_build_filename_base_uses_name_company_role():
    assert (
        build_filename_base("Tarun Kumar", "Meta Platforms", "Java Developer")
        == "Tarun_Kumar_Meta_Platforms_Java_Developer"
    )


def test_sanitize_filename_part_long_name_retains_length():
    long_name = "Tarun_Mannava_Google_Software_Engineer_AI_Machine_Learning_PhD_Early_Career_2027_Start"
    assert len(long_name) > 80
    assert sanitize_filename_part(long_name) == long_name


def test_compact_latex_for_one_page_adjusts_spacing_and_font_on_level2():
    from backend.app.services.pdf import _compact_latex_for_one_page

    sample = (
        "\\documentclass[letterpaper,11pt]{article}\n"
        "\\usepackage{enumitem}\n"
        "\\addtolength{\\topmargin}{-.7in}\n"
        "\\addtolength{\\textheight}{1.4in}\n"
        "\\newcommand{\\resumeItem}[1]{\\item\\small{{#1 \\vspace{-2pt}}}}\n"
        "\\begin{document}\nHello\\end{document}\n"
    )
    lvl1 = _compact_latex_for_one_page(sample, level=1)
    assert "-.82in" in lvl1
    assert "1.65in" in lvl1
    assert r"\vspace{-2pt}" in lvl1
    assert "11pt" in lvl1

    lvl2 = _compact_latex_for_one_page(sample, level=2)
    assert "10pt" in lvl2


