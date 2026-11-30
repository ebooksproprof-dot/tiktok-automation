"""Current source intake regressions; fake API responses are not rights evidence."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from media_providers import PixabayProvider
from media_acquisition import AcquisitionError


class RecentFootage(unittest.TestCase):
    def test_latest_search_does_not_reuse_popular_cache_and_retry_reuses_latest_response(self):
        old={'at':1000,'data':{'hits':[]}}
        cache={'pixabay:cloth':old}
        p=PixabayProvider('fixture-only',cache,now=1001);p.order='latest'
        with patch('media_providers.request',return_value=io.BytesIO(b'{"hits": []}')) as request:
            p.search('cloth','cloth',['cloth'])
        self.assertEqual(request.call_count,1)
        self.assertIn('order=latest',request.call_args.args[0])
        p.search('cloth','cloth',['cloth'])
        self.assertEqual(p.requests,1)
        self.assertIs(cache['pixabay:cloth'],old)
        self.assertIn('pixabay:cloth|order=latest',cache)

    def test_unknown_sort_never_expands_official_api_requests(self):
        p=PixabayProvider('fixture-only',{});p.order='unreviewed'
        with patch('media_providers.request') as request,self.assertRaises(AcquisitionError):
            p.search('cloth','cloth',['cloth'])
        request.assert_not_called()
