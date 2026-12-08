"""Place the example's logos in the package."""

import shutil


def layout(work):
    shutil.copytree(work.source / "Assets", work.layout / "Assets")
