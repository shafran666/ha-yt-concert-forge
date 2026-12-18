from pathlib import Path
R=Path(__file__).resolve().parents[1]
def test_limits():
 s=(R/'yt_concert_forge/server.py').read_text()
 assert "limit=min(cache['limit']+1000,100000)" in s
 assert 'limit>=100000' in s
 assert "VERSION='1.0.5-dev'" in s
def test_dev_isolation():
 c=(R/'yt_concert_forge/config.yaml').read_text()
 assert 'slug: "ytdl_manager_dev"' in c
 assert 'version: "1.0.5-dev"' in c
 assert '/media/dev-test-only' in c
