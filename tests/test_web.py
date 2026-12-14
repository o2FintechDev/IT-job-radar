"""Fichiers de l'interface web."""

import pytest


@pytest.mark.parametrize(
    "path", ["/ui/", "/ui/app.js", "/ui/offers.js", "/ui/add-offer.js", "/ui/styles.css"]
)
def test_browser_revalidates_interface_files(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    again = client.get(path, headers={"If-None-Match": response.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"
