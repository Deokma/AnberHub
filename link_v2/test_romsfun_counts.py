"""RomsFun fixtures matching observed list/grid, alias and pagination markup."""
import unittest
from link_v2.romsfun import get_games, get_platforms, BASE


def listing(platform, canonical, total, page=1, games=12, numbered_next=False):
    heading=f"Public Popular ROMs ({total:,})" if total is not None else "Public Popular ROMs"
    result=[]
    grid=[]
    for i in range(games):
        n=(page-1)*12+i+1
        url=f"{BASE}/roms/{canonical}/fixture-{n}.html"
        art=f"{BASE}/wp-content/uploads/2026/08/fixture-{n}.jpg"
        # List thumbnail lacks alt: title is available in the sibling h3.
        result.append(f'<div class="rf-li"><div class="rf-li-top"><a class="rf-li-th" href="{url}"><img src="{art}" alt=""></a><div class="rf-li-mid"><h3 class="rf-li-title"><a href="{url}">Fixture {n}</a></h3></div></div></div>')
        grid.append(f'<div class="rf-xg"><a href="{url}" title="Fixture {n}"><img alt="Fixture {n}" src="{art}"></a></div>')
    pagination=f'<a href="{BASE}/roms/{platform}/page/{page+1}/#roms">{page+1}</a>' if numbered_next else ""
    return (f'<div class="rf-featured"><a href="{BASE}/roms/{canonical}/unrelated.html" title="Unrelated"><img src="{BASE}/wp-content/uploads/2026/08/featured.jpg"></a></div>'
            '<div id="roms" class="rf-anchor"></div>'
            f'<div><h2 class="text-xl">{heading}</h2></div>'
            '<div class="rf-results"><div class="rf-res-list">'+''.join(result)+'</div>'
            '<div class="rf-res-grid">'+''.join(grid)+'</div></div>'+pagination)


class RomsFunCountTest(unittest.TestCase):
    def test_canonical_aliases_and_exact_counts(self):
        for platform,canonical,total in (("nintendo-3ds","3ds",1679),("ps3","playstation-3",2807),("playstation-2","playstation-2",5459)):
            with self.subTest(platform=platform):
                data=listing(platform,canonical,total,numbered_next=True)
                items,next_,actual,start,end=get_games(platform,platform,loader=lambda _:data,include_counts=True)
                self.assertEqual(len(items),12)
                self.assertEqual((next_,actual,start,end),(True,total,1,12))
                self.assertEqual(items[0]["id"],f"rf:{canonical}:fixture-1")
                self.assertTrue(items[0]["info"].endswith(f"/{canonical}/fixture-1.html"))
                self.assertTrue(items[0]["art"].endswith("fixture-1.jpg"))
                self.assertFalse(any(x["slug"]=="unrelated" for x in items))
                self.assertFalse(any(x["downloadable"] for x in items))

    def test_number_only_next_and_final_page_range(self):
        p="sega-ringedge"
        items,n,total,start,end=get_games(p,"Sega",loader=lambda _:listing(p,p,19,games=12,numbered_next=True),include_counts=True)
        self.assertEqual((len(items),n,total,start,end),(12,True,19,1,12))
        items,n,total,start,end=get_games(p,"Sega",2,loader=lambda _:listing(p,p,19,page=2,games=7),include_counts=True)
        self.assertEqual((len(items),n,total,start,end),(7,False,19,13,19))

    def test_global_count_and_page2(self):
        p="game-boy-advance"
        items,n,total,start,end=get_games(p,"GBA",2,loader=lambda _:listing(p,p,2721,page=2,numbered_next=True),include_counts=True)
        self.assertEqual((len(items),n,total,start,end),(12,True,2721,13,24))

    def test_explicit_empty_is_not_parse_error(self):
        p="gba"
        self.assertEqual(get_games(p,"GBA",loader=lambda _:listing(p,p,0,games=0),include_counts=True),([],False,0,0,0))
        data='<div id="roms"></div><h2>Popular ROMs</h2><div class="rf-results"><p>No <b>ROMs</b> found.</p></div>'
        self.assertEqual(get_games(p,"GBA",loader=lambda _:data,include_counts=True),([],False,0,0,0))
        with self.assertRaisesRegex(ValueError,"Game list not recognized"):
            get_games(p,"GBA",loader=lambda _:listing(p,p,100,games=0),include_counts=True)

    def test_unknown_count_and_incomplete_page_do_not_fake_range(self):
        p="gba"
        items,n,total,start,end=get_games(p,"GBA",loader=lambda _:listing(p,p,None,games=3),include_counts=True)
        self.assertEqual((len(items),n,total,start,end),(3,False,None,1,3))
        items,n,total,start,end=get_games(p,"GBA",2,loader=lambda _:listing(p,p,100,page=2,games=3,numbered_next=True),include_counts=True)
        self.assertEqual((len(items),n,total,start,end),(3,True,100,None,None))

    def test_legacy_fixture_return_pair(self):
        data='<a class="rf-li-th" href="https://romsfun.com/roms/gba/fixture.html"><img src="https://romsfun.com/wp-content/uploads/2021/04/art.webp" alt="Fixture"></a><a href="https://romsfun.com/roms/gba/page/2/#roms">2</a><a class="rf-li-th" href="https://romsfunXcom/roms/gba/fake.html"><img alt="Fake" src="https://evil.example/fake.png"></a>'
        entries,has_next=get_games("gba","GBA",loader=lambda _:data)
        self.assertEqual(len(entries),1)
        self.assertTrue(has_next)

    def test_grid_only_title_and_lazy_image(self):
        p="ps3"
        data='<div id="roms"></div><h2>PS3 Popular ROMs (1)</h2><div class="rf-results"><div class="rf-res-grid"><a href="https://romsfun.com/roms/playstation-3/fixture.html" title="Fixture"><img alt="" src="data:image/gif;base64,abc" data-src="https://romsfun.com/wp-content/uploads/2026/08/art.webp"></a></div></div>'
        entries,n,total,start,end=get_games(p,"PS3",loader=lambda _:data,include_counts=True)
        self.assertEqual((len(entries),n,total,start,end),(1,False,1,1,1))
        self.assertTrue(entries[0]["art"].endswith("/art.webp"))

    def test_list_only_title_sibling_preserves_image(self):
        p="gba"
        data='<div id="roms"></div><h2>GBA Popular ROMs (1)</h2><div class="rf-results"><div class="rf-res-list"><a class="rf-li-th" href="/roms/gba/fixture.html"><img src="/wp-content/uploads/2026/08/art.webp" alt=""></a><h3 class="rf-li-title"><a href="/roms/gba/fixture.html">Fixture</a></h3></div></div>'
        entries,_,_,_,_=get_games(p,"GBA",loader=lambda _:data,include_counts=True)
        self.assertEqual(len(entries),1)
        self.assertEqual(entries[0]["title"],"Fixture")
        self.assertTrue(entries[0]["art"].endswith("/art.webp"))


if __name__=="__main__":
    unittest.main()