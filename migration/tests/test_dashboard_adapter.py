import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import time
sys.path.insert(0,str(Path(os.environ["WPO_ENGINE_ROOT"]).resolve()))
import wpo_overview as overview

class DashboardAdapter(unittest.TestCase):
    def test_auth_shell_assets_and_native_controls(self):
        html='<html><head></head><body><div class="app"><div class="workspace"><main>Native controls</main></div></div></body></html>'
        result=overview.decorate(html,'dashboard')
        self.assertIn('id="wpo-engine-sidebar"',result)
        self.assertIn('id="wpo-engine-dashboard"',result)
        self.assertIn('/wpp-sub/_sapphire/assets/',result)
        self.assertIn('Native controls',result)
        self.assertNotIn('id="wpo-engine-dashboard"',overview.decorate(html,'users'))
    def test_old_or_empty_sample_is_not_reported_as_live(self):
        with patch.object(overview.wpp_metrics,'dashboard_data',return_value={'latest':{'time':1}}):
            self.assertEqual(overview.overview()['latest'],{})
    def test_real_metrics_pass_without_credentials(self):
        with patch.object(overview.wpp_metrics,'dashboard_data',return_value={'latest':{'time':time.time(),'cpu':42,'secret':'private'},'history':[]}):
            with patch.object(overview,'count_sockets',return_value=3):
                result=overview.overview()
                self.assertEqual(result['latest']['cpu'],42)
                self.assertEqual(result['latest']['tcp_count'],3)
                self.assertNotIn('secret',result['latest'])
