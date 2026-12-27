import json
from email.message import Message
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtGui import QImage
from link_v2.steam_bridge import (public_profile,fetch_public_games,steam_artwork,_LoginRequired,_CommunityNoRedirect,
                                  _active_steam_id,local_steam_id)

SID="76561198000000000"
URL="https://steamcommunity.com/profiles/"+SID
XML=lambda games:("<gamesList><steamID64>"+SID+"</steamID64><games>"+games+"</games></gamesList>").encode()
GAME="<game><appID>504230</appID><name><![CDATA[Celeste]]></name></game>"

class Response:
    def __init__(self,data,url,ctype):
        self.data=data;self.url=url;self.headers=Message();self.headers["Content-Type"]=ctype
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def geturl(self):return self.url
    def read(self,n):return self.data[:n]

class Opener:
    def __init__(self,data,ctype="application/xml",url=None):
        self.data=data;self.ctype=ctype;self.url=url;self.request=None
    def open(self,request,timeout):
        self.request=request;return Response(self.data,self.url or request.full_url,self.ctype)

class PublicTests(unittest.TestCase):
    def test_exact_identity_and_consent(self):
        for v in (SID,URL,URL+"/games?tab=all","https://steamcommunity.com/id/Example"):
            self.assertIsNotNone(public_profile(v))
        for v in ("https://steamcommunity.com.evil/id/foo","http://steamcommunity.com/id/foo","https://user@steamcommunity.com/id/foo","https://steamcommunity.com/id/foo?token=bad","username","12345678901234567"):
            self.assertIsNone(public_profile(v))
        with patch("link_v2.steam_bridge.build_opener") as op:
            self.assertEqual(fetch_public_games(SID,False)["state"],"consent_required")
            self.assertEqual(fetch_public_games("not a profile",True)["state"],"invalid")
            op.assert_not_called()

    def test_xml_and_empty_private_and_malformed_distinct(self):
        op=Opener(XML(GAME))
        self.assertEqual(fetch_public_games(SID,True,_opener=op),dict(state="visible",games=[dict(appId="504230",name="Celeste")]))
        self.assertFalse(op.request.has_header("Cookie"));self.assertFalse(op.request.has_header("Authorization"))
        self.assertEqual(fetch_public_games(SID,True,_opener=Opener(XML(""))),dict(state="visible",games=[]))
        self.assertEqual(fetch_public_games(SID,True,_opener=Opener(b"<gamesList><error>This profile is private.</error></gamesList>"))["state"],"private")
        for bad in (b"<gamesList/>",b"<!DOCTYPE x><gamesList/>",XML(GAME).replace(SID.encode(),b"76561198000000001"),XML(GAME*2)):
            self.assertEqual(fetch_public_games(SID,True,_opener=Opener(bad))["state"],"unavailable")

    def test_html_explicit_json_and_correct_profile(self):
        html=("<script>var g_rgProfileData = "+json.dumps(dict(steamid=SID,url="https://steamcommunity.com/id/Example/"))+"; var g_rgGames = "+json.dumps([dict(appid=504230,name="Celeste")])+";</script>").encode()
        response=Opener(html,"text/html")
        self.assertEqual(fetch_public_games("https://steamcommunity.com/id/Example",True,_opener=response)["state"],"visible")
        self.assertEqual(fetch_public_games("https://steamcommunity.com/id/Other",True,_opener=response)["state"],"unavailable")
        self.assertEqual(fetch_public_games(SID,True,_opener=Opener(b'<a href="/app/504230">Celeste</a>',"text/html"))["state"],"unavailable")
        self.assertEqual(fetch_public_games(SID,True,_opener=Opener(html.replace(b"<script>",b"<p>").replace(b"</script>",b"</p>"),"text/html"))["state"],"unavailable")

    def test_login_redirect_stopped(self):
        with patch("link_v2.steam_bridge.build_opener") as op:
            op.return_value.open.side_effect=_LoginRequired()
            self.assertEqual(fetch_public_games(SID,True)["state"],"login_required")
        handler=_CommunityNoRedirect()
        with self.assertRaises(_LoginRequired):
            handler.redirect_request(None,None,302,"",None,"https://steamcommunity.com/login/?redir=x")
        with self.assertRaises(ValueError):
            handler.redirect_request(None,None,302,"",None,"https://evil.invalid/login/")
        self.assertEqual(fetch_public_games(SID,True,_opener=Opener(XML(GAME),url="https://evil.invalid/"))["state"],"unavailable")

    def test_active_registry_prefill_and_exact_valid_art(self):
        with patch("link_v2.steam_bridge._active_steam_id",return_value=SID):
            self.assertEqual(local_steam_id(),SID)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).absolute()
            img=root/"appcache"/"librarycache"/"504230"/"library_header.jpg"
            img.parent.mkdir(parents=True)
            pic=QImage(16,16,QImage.Format.Format_RGB32);pic.fill(0xff223344);self.assertTrue(pic.save(str(img)))
            self.assertEqual(steam_artwork("504230",[root]),img.as_uri())
            self.assertEqual(steam_artwork("504231",[root]),"")
            img.write_text("not artwork")
            self.assertEqual(steam_artwork("504230",[root]),"")

if __name__=="__main__":unittest.main()
