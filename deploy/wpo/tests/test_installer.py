import importlib.util
import unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location("installer",Path(__file__).resolve().parents[1]/"install-wpo.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class InstallResultTests(unittest.TestCase):
    def test_interactive_result_clears_visible_screen_only(self):
        import io
        from unittest.mock import patch
        output=io.StringIO()
        with patch.object(m.sys,"stdout",output), patch.object(output,"isatty",return_value=True), patch.dict(m.os.environ,{"TERM":"xterm"}):
            m.show_panel_install_result("panel.example.com","panel-owner","test-password-123")
        result=output.getvalue()
        self.assertTrue(result.startswith("\033[2J\033[H"))
        self.assertNotIn("\033[3J",result)
        self.assertIn("УСТАНОВКА ЗАВЕРШЕНА ✓",result)
        self.assertIn("Web Panel Online",result)
        self.assertNotIn("WPO",result)
        self.assertIn("https://panel.example.com",result)
        self.assertIn("Логин:   panel-owner",result)
        self.assertIn("Пароль:  test-password-123",result)

    def test_redirected_result_contains_no_clear_sequence(self):
        import io
        from unittest.mock import patch
        output=io.StringIO()
        with patch.object(m.sys,"stdout",output):
            m.show_panel_install_result("panel.example.com","panel-owner","test-password")
        self.assertNotIn("\033",output.getvalue())
        self.assertIn("Пароль:  test-password",output.getvalue())


class PanelCredentialsInputTests(unittest.TestCase):
    def test_accepts_custom_visible_password_without_confirmation(self):
        from unittest.mock import patch
        for password in ("admin1","admin","a","StrongPanelPassword123!"):
            with self.subTest(password=password), patch("builtins.input",side_effect=["admin",password]) as prompt:
                self.assertEqual(m.collect_panel_credentials(),("admin",password))
                self.assertEqual(prompt.call_count,2)

    def test_retries_invalid_username_and_empty_password(self):
        from unittest.mock import patch
        with patch("builtins.input",side_effect=["bad user","admin","","   ","admin1"]):
            self.assertEqual(m.collect_panel_credentials(),("admin","admin1"))


class InitialCredentialsTests(unittest.TestCase):
    def test_retries_failed_credential_write_and_restarts_only_after_success(self):
        from unittest.mock import patch
        with patch.object(m,"wait_initial_port"), patch.object(m.time,"sleep"), \
             patch.object(m,"compose",side_effect=[RuntimeError("Команда docker завершилась с кодом 137"),
                 "Failed to update username and password", "Username and password updated successfully", None]) as compose:
            m.configure_initial_credentials("panel","panel-owner","test-secret",12054,True)
        self.assertEqual(compose.call_count,4)
        self.assertEqual(compose.call_args_list[-1].args,("restart","panel"))
        self.assertIn("GOMEMLIMIT=128MiB",compose.call_args_list[0].args)
        configured=compose.call_args_list[2].args
        self.assertEqual(configured[configured.index("-username")+1],"panel-owner")
        self.assertEqual(configured[configured.index("-password")+1],"test-secret")

    def test_unconfirmed_password_is_fatal(self):
        from unittest.mock import patch
        with patch.object(m,"wait_initial_port"), patch.object(m.time,"sleep"), \
             patch.object(m,"compose",return_value="Failed to update username and password") as compose:
            with self.assertRaisesRegex(RuntimeError,"Запись учётных данных не подтверждена"):
                m.configure_initial_credentials("panel","panel-owner","test-secret",12054)
        self.assertEqual(compose.call_count,3)

    def test_https_login_checks_csrf_and_authenticated_session(self):
        import io, json
        from unittest.mock import patch, Mock
        redirect=m.urllib.error.HTTPError("https://panel.example.com/",307,"redirect",{"Location":"/panel/"},None)
        opener=Mock()
        opener.open.side_effect=[io.BytesIO(b'{"success":true,"obj":"csrf"}'),
                                 io.BytesIO(b'{"success":true}'),redirect]
        with patch.object(m.urllib.request,"build_opener",return_value=opener):
            m.verify_panel_login("panel.example.com","panel-owner","test-secret")
        request=opener.open.call_args_list[1].args[0]
        self.assertEqual(request.full_url,"https://panel.example.com/login")
        self.assertEqual(json.loads(request.data)["username"],"panel-owner")
        self.assertEqual(json.loads(request.data)["password"],"test-secret")
        self.assertEqual(request.get_header("X-csrf-token"),"csrf")
        self.assertEqual(opener.open.call_count,3)

    def test_https_login_rejects_wrong_password_and_missing_session(self):
        import io
        from unittest.mock import patch, Mock
        for result in (b'{"success":false}',b'{"success":true}'):
            opener=Mock()
            opener.open.side_effect=[io.BytesIO(b'{"success":true,"obj":"csrf"}'),
                                     io.BytesIO(result),io.BytesIO(b"login page")]
            with patch.object(m.urllib.request,"build_opener",return_value=opener):
                with self.assertRaises(RuntimeError):
                    m.verify_panel_login("panel.example.com","panel-owner","test-secret")

class InstallerTests(unittest.TestCase):
    def test_panel_and_node(self):
        c=m.compose_config("panel.example.com","fi.example.com","sub.example.com")
        self.assertEqual(set(c["services"]),{"nginx","panel","node"})
        n=c["services"]["node"]
        self.assertIn("443:443/udp",n["ports"])
        self.assertNotIn("443:443/tcp",n["ports"])
        self.assertIn("443:443/tcp",c["services"]["nginx"]["ports"])
        self.assertNotEqual(n["volumes"][0],c["services"]["panel"]["volumes"][0])
    def test_node_only(self):
        c=m.compose_config(None,"msk.example.com",None)
        self.assertEqual(set(c["services"]),{"nginx","node"})
        config=m.nginx_config(None,"msk.example.com",None)
        self.assertIn("default node_https",config)
        self.assertIn("server node:443 resolve",config)
        self.assertIn("server nginx:9443 resolve backup",config)
        self.assertNotIn("panel:2053",config)
        self.assertIn("location /panel/api/",config)
        self.assertIn("return 404",config)
    def test_bootstrap(self):
        c=m.compose_config("panel.example.com","fi.example.com","sub.example.com",False)
        self.assertEqual(set(c["services"]),{"nginx"})
        self.assertEqual(c["services"]["nginx"]["ports"],["80:80"])
        conf=m.nginx_config("panel.example.com","fi.example.com","sub.example.com",False)
        self.assertIn("/.well-known/acme-challenge/",conf)
        self.assertNotIn("ssl_certificate",conf)
    def test_public_port_and_subscription(self):
        conf=m.nginx_config("panel.example.com","fi.example.com","sub.example.com")
        self.assertIn("panel.example.com nginx:9443",conf)
        self.assertIn("sub.example.com nginx:9443",conf)
        self.assertIn("proxy_pass http://panel:2096",conf)
        self.assertIn("listen 443;",conf)


class PreflightTests(unittest.TestCase):
    def resolver(self, ips):
        return lambda name,port:[(2,1,6,"",(ip,0)) for ip in ips]
    def test_public_dns(self):
        self.assertTrue(m.check_addresses(["a.example.com"],["87.58.213.245"],self.resolver(["87.58.213.245"])))
    def test_wrong_dns(self):
        with self.assertRaises(RuntimeError):
            m.check_addresses(["a.example.com"],["87.58.213.245"],self.resolver(["109.61.108.114"]))
    def test_private_dns(self):
        with self.assertRaises(RuntimeError):
            m.check_addresses(["a.example.com"],[],self.resolver(["127.0.0.1"]))
    def test_profile_requests(self):
        from unittest.mock import patch
        import json
        with patch.object(m,"api",side_effect=[{"privateKey":"private","publicKey":"public"},None,None,None]) as f:
            m.profiles("http://localhost","test-token","fi.example.com")
        adds=[x.args[3] for x in f.call_args_list if x.args[2]=="inbounds/add"]
        self.assertEqual([x["protocol"] for x in adds],["vless","hysteria"])
        self.assertTrue(all(x["port"]==443 and x["shareAddr"]=="fi.example.com" for x in adds))
        self.assertEqual(json.loads(adds[0]["streamSettings"])["security"],"reality")
        self.assertEqual(json.loads(adds[1]["streamSettings"])["security"],"tls")
        self.assertEqual(json.loads(adds[1]["settings"])["version"],2)
        tls=json.loads(adds[1]["streamSettings"])["tlsSettings"]
        self.assertEqual(tls["alpn"],["h3"])
        self.assertEqual(tls["minVersion"],"1.3")
        self.assertEqual(tls["certificates"][0]["keyFile"],"/etc/letsencrypt/live/fi.example.com/privkey.pem")
        reality=json.loads(adds[0]["streamSettings"])["realitySettings"]
        self.assertEqual(reality["target"],"nginx:9443")
        self.assertEqual(reality["serverNames"],["fi.example.com"])
        self.assertEqual(reality["minClientVer"],"1.0.0")
        self.assertNotIn("minClientVer",json.loads(adds[1]["streamSettings"]))
    def test_country_label(self):
        self.assertEqual(m.node_label("Финляндия","fi"),"🇫🇮 Финляндия")
        self.assertEqual(m.node_label("Москва","RU"),"🇷🇺 Москва")
        self.assertEqual(m.node_label("Нода",""),"Нода")
        with self.assertRaises(ValueError): m.node_label("Нода","FIN")
    def test_named_profiles(self):
        from unittest.mock import patch
        with patch.object(m,"api",side_effect=[{"privateKey":"private","publicKey":"public"},None,None,None]) as f:
            m.profiles("http://localhost","token","fi.example.com","🇫🇮 Финляндия")
        adds=[x.args[3] for x in f.call_args_list if x.args[2]=="inbounds/add"]
        self.assertEqual([x["remark"] for x in adds],["VLESS Reality","Hysteria 2"])
    def test_secret_not_in_error(self):
        from unittest.mock import patch
        from subprocess import CompletedProcess
        with patch.object(m.subprocess,"run",return_value=CompletedProcess(["cmd"],1,"","")):
            with self.assertRaisesRegex(RuntimeError,"Команда cmd") as e:
                m.run("cmd","secret",capture=True)
            self.assertNotIn("secret",str(e.exception))
    def test_valid_nginx_domains(self):
        with self.assertRaises(ValueError):
            m.nginx_config("panel.example.com; bad","fi.example.com","sub.example.com")

if __name__=="__main__": unittest.main()

class PromptOrderTests(unittest.TestCase):
    def test_panel_domain_order(self):
        from unittest.mock import patch, call
        from types import SimpleNamespace
        args=SimpleNamespace(mode="panel",panel=None,sub=None,node=None)
        with patch("builtins.input",side_effect=["panel.example.com","sub.example.com","fi.example.com"]) as prompt:
            panel,node,sub,domains=m.collect_domains(args)
        self.assertEqual(prompt.call_args_list,[call("Домен панели: "),call("Домен подписки: "),call("Домен ноды: ")])
        self.assertEqual((panel,node,sub),("panel.example.com","fi.example.com","sub.example.com"))

class UninstallTests(unittest.TestCase):
    def test_cancel_no_changes(self):
        from unittest.mock import patch
        with patch.object(m.os,"geteuid",return_value=0), patch("builtins.input",return_value="no"), patch.object(m,"run") as run, patch.object(m.shutil,"rmtree") as rm:
            m.uninstall()
            run.assert_not_called()
            rm.assert_not_called()

    def test_n_returns_to_menu(self):
        from unittest.mock import patch
        import io
        from contextlib import redirect_stdout
        output=io.StringIO()
        with patch.object(m,"maintenance_lock"), patch.object(m.os,"geteuid",return_value=0), patch.object(m.sys,"argv",["installer"]), patch("builtins.input",side_effect=["9","n","0"]) as prompt, patch.object(m,"run") as run, patch.object(m.shutil,"rmtree") as rm, redirect_stdout(output):
            m.main()
        self.assertEqual(output.getvalue().count("Установка Web Panel Online"),2)
        self.assertNotIn("WPO  ·  Web Panel Online",output.getvalue())
        self.assertEqual(prompt.call_count,3)
        run.assert_not_called()
        rm.assert_not_called()

    def test_dependency_cleanup_owned_only(self):
        from unittest.mock import patch
        with patch.object(m.shutil,"which",return_value=None), patch.object(m,"installed_packages",return_value={"docker.io ii ","certbot ii ","python3 ii "}), patch.object(m,"run") as run, patch.object(m.Path,"glob",return_value=[]):
            m.cleanup_dependencies({"packages":["certbot"]})
            run.assert_any_call("apt-get","purge","-y","certbot")
            self.assertFalse(any("docker.io" in c.args for c in run.call_args_list))

    def test_dependency_cleanup_preserves_shared_docker(self):
        from unittest.mock import patch
        with patch.object(m.shutil,"which",return_value="/usr/bin/docker"), patch.object(m,"installed_packages",return_value={"docker.io ii ","docker-compose-v2 ii "}), patch.object(m,"run",return_value="other\n") as run, patch.object(m.Path,"glob",return_value=[]):
            m.cleanup_dependencies({"packages":["docker.io","docker-compose-v2"],"nginx":True})
            self.assertFalse(any(c.args[:2]==("apt-get","purge") or c.args[:2]==("systemctl","disable") for c in run.call_args_list))

    def test_progress_on_success_and_pause(self):
        from unittest.mock import patch
        import io
        from contextlib import redirect_stdout
        output=io.StringIO()
        with patch.object(m.os,"geteuid",return_value=0), patch("builtins.input",side_effect=["y",""]) as prompt, patch.object(m.shutil,"which",return_value=None), patch.object(m.Path,"is_file",return_value=False), patch.object(m.Path,"is_dir",return_value=False), patch.object(m.Path,"is_symlink",return_value=False), patch.object(m.Path,"exists",return_value=False), patch.object(m.Path,"unlink"), patch.object(m,"cleanup_dependencies",return_value=[]), redirect_stdout(output):
            m.uninstall()
        for step in range(1,5):
            self.assertIn(f"[{step}/4]",output.getvalue())
        self.assertIn("Удаление завершено успешно",output.getvalue())
        self.assertEqual(prompt.call_count,2)

    def test_node_name_is_not_domain(self):
        from unittest.mock import patch
        with patch.object(m,"api") as api:
            m.register("https://panel.example.com","token","fi.example.com","node-token","Finland")
        payload=api.call_args.args[3]
        self.assertEqual(payload["name"],"Finland")
        self.assertEqual(payload["address"],"fi.example.com")

    def test_wpo_replacement_selection_and_registration(self):
        from unittest.mock import patch
        rows=[{"id":1,"name":"Finland","address":"fi.example.com","enable":True,"status":"online"},
              {"id":2,"name":"Moscow","address":"old.example.com","enable":True,"status":"offline"}]
        with patch.object(m,"api",return_value=rows), patch("builtins.input",return_value="1"):
            selected=m.choose_replacement("https://panel.example.com","admin-token")
        self.assertEqual(selected["id"],2)
        with patch.object(m,"api") as api:
            m.register("https://panel.example.com","admin-token","new.example.com","node-token","Moscow",selected)
        self.assertEqual(api.call_args.args[2],"nodes/replaceWPO/2")
        self.assertEqual(api.call_args.args[3]["expectedAddress"],"old.example.com")
        self.assertEqual(api.call_args.args[3]["address"],"new.example.com")

    def test_replacement_uses_saved_route_or_explicit_legacy_choice(self):
        from unittest.mock import patch
        replacement={"id":2,"name":"Moscow","address":"old.example.com"}
        with patch.object(m,"api",return_value={"entryId":2,"exitId":1}), patch("builtins.input") as prompt:
            self.assertEqual(m.choose_replacement_route("https://panel.example.com","token",replacement),{})
            prompt.assert_not_called()
        rows=[{"id":1,"name":"Finland","enable":True}]
        with patch.object(m,"api",side_effect=[None,rows]), patch("builtins.input",return_value="1"):
            route=m.choose_replacement_route("https://panel.example.com","token",replacement)
        self.assertEqual(route["cascade"]["entryId"],2)
        self.assertEqual(route["cascade"]["exitId"],1)
        with patch.object(m,"api",side_effect=[None,rows]), patch("builtins.input",return_value="0"):
            self.assertEqual(m.choose_replacement_route("https://panel.example.com","token",replacement),{"direct":True})

    def test_certificate_missing_is_not_success(self):
        from unittest.mock import patch
        import io
        from contextlib import redirect_stdout
        output=io.StringIO()
        with patch.object(m,"run"), patch.object(m.Path,"is_file",return_value=False), redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError,"Сертификат или ключ не найден"):
                m.issue_certificate("fi.example.com","test@example.com",1,3)
        self.assertNotIn("Сертификат установлен:",output.getvalue())

    def test_email_retry(self):
        from unittest.mock import patch
        with patch("builtins.input",side_effect=["ьmail@gmail.com","bad@","mail@gmail.com"]) as prompt:
            self.assertEqual(m.collect_email(),"mail@gmail.com")
        self.assertEqual(prompt.call_count,3)

    def test_default_runtime_uses_release_archive_without_registry_pull(self):
        import io, hashlib
        from unittest.mock import patch
        tag="wpo-app-"+"a"*40
        image="ghcr.io/tonymaster14/wpo:wpo-0.4.29"
        package=b"runtime archive"
        checksum=(hashlib.sha256(package).hexdigest()+"  wpo-runtime-amd64.tar.gz\n").encode()
        with patch.dict(m.os.environ,{"WPO_RELEASE_IMAGE":image,"WPO_RELEASE_TAG":tag}), \
             patch.object(m,"run",return_value="") as run, \
             patch.object(m.urllib.request,"urlopen",side_effect=[io.BytesIO(package),io.BytesIO(checksum)]) as fetch:
            m.build_image()
        self.assertEqual([c.args[:2] for c in run.call_args_list],[("docker","image"),("docker","load"),("docker","image"),("docker","tag")])
        self.assertEqual(fetch.call_args_list[0].args[0],"https://github.com/TonyMaster14/WPO/releases/download/"+tag+"/wpo-runtime-amd64.tar.gz")
        self.assertEqual(run.call_args.args,("docker","tag",image,m.IMAGE))

    def test_default_runtime_rejects_bad_checksum_before_loading(self):
        import io
        from unittest.mock import patch
        image="ghcr.io/tonymaster14/wpo:wpo-0.4.29"
        with patch.dict(m.os.environ,{"WPO_RELEASE_IMAGE":image,"WPO_RELEASE_TAG":"wpo-app-"+"a"*40}), \
             patch.object(m,"run",return_value="") as run, \
             patch.object(m.urllib.request,"urlopen",side_effect=[io.BytesIO(b"archive"),io.BytesIO(b"0"*64)]) :
            with self.assertRaisesRegex(RuntimeError,"Контрольная сумма образа WPO"):
                m.build_image()
        run.assert_called_once()

    def test_default_runtime_reuses_existing_local_image(self):
        from unittest.mock import patch
        image="ghcr.io/tonymaster14/wpo:wpo-0.4.29"
        with patch.dict(m.os.environ,{"WPO_RELEASE_IMAGE":image}), patch.object(m,"run",return_value="sha256:local") as run, patch.object(m.urllib.request,"urlopen") as fetch:
            m.build_image()
        fetch.assert_not_called()
        self.assertEqual(run.call_args.args,("docker","tag",image,m.IMAGE))

    def test_native_build_has_explicit_arch(self):
        from unittest.mock import patch
        with patch.object(m.platform,"machine",return_value="x86_64"), patch.object(m,"run") as run:
            m.build_image()
        self.assertIn("TARGETARCH=amd64",run.call_args.args)
        self.assertNotIn("BUILDPLATFORM", (m.SOURCE/"deploy/docker/Dockerfile").read_text())

    def test_resume_only_bootstrap(self):
        from unittest.mock import patch
        import tempfile, json
        with tempfile.TemporaryDirectory() as d, patch.object(m,"ROOT",Path(d)):
            domains=["panel.example.com","fi.example.com","sub.example.com"]
            for domain in domains:
                p=Path(d)/"sites"/domain
                p.mkdir(parents=True)
                (p/"index.html").write_text("ok")
            (Path(d)/"install-stage").write_text("Установка панели и ноды\n")
            (Path(d)/"compose.json").write_text(json.dumps(m.compose_config(*domains,False)))
            self.assertTrue(m.resumable_build(*domains,domains))
            # Current installs have only node and subscription roots, not a panel site.
            (Path(d)/"sites"/domains[0]/"index.html").unlink()
            (Path(d)/"sites"/domains[0]).rmdir()
            self.assertTrue(m.resumable_build(*domains,domains))
            (Path(d)/"credentials").write_text("existing")
            self.assertFalse(m.resumable_build(*domains,domains))

    def test_prebuilt_image_skips_build(self):
        from unittest.mock import patch
        image="ghcr.io/example/wpo@sha256:"+"a"*64
        with patch.dict(m.os.environ,{"WPO_RELEASE_IMAGE":image}), patch.object(m,"run") as run:
            m.build_image()
        self.assertEqual([c.args[:2] for c in run.call_args_list],[("docker","pull"),("docker","tag")])

    def test_fast_build_uses_bundled_frontend(self):
        from unittest.mock import patch
        with patch.dict(m.os.environ,{"WPO_RELEASE_IMAGE":""}), patch.object(m.platform,"machine",return_value="x86_64"), patch.object(m.Path,"is_file",return_value=True), patch.object(m,"run") as run:
            m.build_image()
        self.assertIn(str(m.SOURCE/"deploy/docker/Dockerfile.fast"),run.call_args.args)
        self.assertNotIn("npm ci",(m.SOURCE/"deploy/docker/Dockerfile.fast").read_text())

class FastUpdateTests(unittest.TestCase):
    def test_update_checks_published_application(self):
        from unittest.mock import patch
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"state.json").write_text("{}")
            with patch.object(m,"ROOT",root), patch.object(m,"compose"), patch.object(m,"repair_installation") as repair, patch.object(m,"download_app",return_value=None) as download:
                m.update()
                repair.assert_called_once()
                download.assert_called_once()

    def test_panel_style_does_not_change_host_data(self):
        config=m.nginx_config("panel.example.com","fi.example.com","sub.example.com")
        self.assertIn('href="/wpo-panel.css?v=23"',config)
        self.assertIn('server nginx:9443 resolve backup',config)

    def test_distinct_reality_sni_routes_node_site(self):
        conf=m.nginx_config("panel.example.com","fi.example.com","sub.example.com",node_site_direct=True)
        self.assertIn("fi.example.com nginx:9443;",conf)
        self.assertIn("default node_https;",conf)
        self.assertNotIn("fi.example.com nginx:9443;",m.nginx_config("panel.example.com","fi.example.com","sub.example.com"))

class ComponentPreparationTests(unittest.TestCase):
    def test_node_prepares_all_components(self):
        from unittest.mock import patch
        from pathlib import Path
        binary=Path("/tmp/wpo-app")
        with patch.object(m,"ThreadingHTTPServer") as server, patch.object(m,"Thread"), patch.object(m,"ensure_nginx_image") as nginx, patch.object(m,"build_image") as image, patch.object(m,"require_app",return_value=binary) as app, patch.object(m,"issue_certificate") as cert:
            self.assertEqual(m.prepare_node_components("node.example.com","admin@example.com"),binary)
            nginx.assert_called_once()
            image.assert_called_once()
            app.assert_called_once()
            cert.assert_called_once_with("node.example.com","admin@example.com",1,1)
            server.return_value.__enter__.return_value.shutdown.assert_called_once()

    def test_missing_release_is_error(self):
        from unittest.mock import patch
        with patch.object(m,"download_app",return_value=None):
            with self.assertRaisesRegex(RuntimeError,"не опубликовано"):
                m.require_app()

class NodeSiteLanguageTests(unittest.TestCase):
    def test_automatic_language_without_prompts_or_network(self):
        from unittest.mock import patch
        cases = [
            ("МСК", "node.example.com", "ru"),
            ("MOSCOW", "node.example.com", "ru"),
            ("moscow", "node.example.com", "ru"),
            ("MSK", "node.example.com", "ru"),
            ("msk", "node.example.com", "ru"),
            ("Msk", "node.example.com", "ru"),
            ("Novosibirsk", "node.example.com", "ru"),
            ("НОВОСИБИРСК", "node.example.com", "ru"),
            ("Sweden", "node.example.com", "en"),
            ("FINLAND", "node.example.com", "en"),
            ("Москва 2", "node.example.com", "ru"),
            ("Moscow-01", "node.example.com", "ru"),
            ("🇷🇺 Node", "node.example.com", "ru"),
            ("Node", "msk01.example.com", "ru"),
            ("Финляндия", "fi.example.ru", "en"),
            ("Германия", "de.example.ru", "en"),
            ("🇫🇮 Finland", "msk.example.com", "en"),
            ("Germany", "de.example.com", "en"),
            ("Node", "node.example.com", "en"),
            ("Brussels", "be.example.com", "en"),
        ]
        with patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
            for name, domain, want in cases:
                with self.subTest(name=name, domain=domain):
                    self.assertEqual(m.collect_site_language(node_name=name, node_domain=domain), want)

    def test_explicit_language_overrides_automatic_selection(self):
        self.assertEqual(m.collect_site_language("en", node_name="Москва"), "en")
        self.assertEqual(m.collect_site_language("ru", node_name="Finland"), "ru")

    def test_existing_site_language_switch_persists(self):
        import json
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = {"node": "msk.example.com", "panel": None, "sub": None, "site_language": "en"}
            (root / "state.json").write_text(json.dumps(state))
            import zipfile
            archive=root/"localized.zip"
            with zipfile.ZipFile(archive,"w") as z:
                z.writestr("repo/ru/index.html", '<html lang="ru"><h1>Русский сайт</h1></html>')
                z.writestr("repo/en/index.html", '<html lang="en"><h1>English site</h1></html>')
            with patch.object(m, "ROOT", root):
                m.set_site_language("ru",archive)
                self.assertEqual(json.loads((root / "state.json").read_text())["site_language"], "ru")
                self.assertIn('<html lang="ru">', (root / "sites/msk.example.com/index.html").read_text())
                m.set_site_language("en",archive)
                self.assertEqual(json.loads((root / "state.json").read_text())["site_language"], "en")
                self.assertIn('<html lang="en">', (root / "sites/msk.example.com/index.html").read_text())

class PublicSubscriptionSiteTests(unittest.TestCase):
    def test_public_page_is_separate_from_personal_assets(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            target=root/"sites"/"sub.example.com"
            target.mkdir(parents=True)
            private=target/"wpo-sub.js"
            private.write_text("unchanged")
            with patch.object(m,"ROOT",root):
                m.write_public_subscription_page("sub.example.com")
            page=(target/"index.html").read_text()
            self.assertIn(page,m.PUBLIC_SUBSCRIPTION_TEMPLATES)
            self.assertIn('lang="en"',page)
            self.assertIn("<article>",page)
            self.assertNotIn("Web Panel Online",page)
            self.assertNotIn("Персональная подписка",page)
            self.assertNotIn("<script",page)
            self.assertEqual(private.read_text(),"unchanged")
            self.assertEqual((target/"index.html").stat().st_mode & 0o777,0o644)

    def test_site_only_refresh_uses_configured_domain(self):
        import json, io, tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"state.json").write_text(json.dumps({"panel":"panel.example.com","sub":"sub.example.com"}))
            with patch.object(m,"ROOT",root), patch.object(m.secrets,"choice",return_value=m.PUBLIC_SUBSCRIPTION_TEMPLATES[0]), patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(m.PUBLIC_SUBSCRIPTION_TEMPLATES[0].encode())) as fetch, patch.object(m,"compose") as compose:
                m.refresh_public_subscription_site()
                fetch.assert_called_once_with("https://sub.example.com/",timeout=15)
                compose.assert_not_called()

    def test_root_does_not_replace_subscription_routes(self):
        conf=m.nginx_config("panel.example.com","fi.example.com","sub.example.com")
        self.assertIn("root /sites/sub.example.com; index index.html; location = / { try_files /index.html =404; }",conf)
        for route in ("/sub/","/json/","/clash/"):
            self.assertIn(route,conf)
        self.assertIn("proxy_pass http://panel:2096",conf)

    def test_public_templates_english_distinct_and_static(self):
        import re
        pages=m.PUBLIC_SUBSCRIPTION_TEMPLATES
        self.assertGreaterEqual(len(pages),4)
        self.assertEqual(len(set(pages)),len(pages))
        for page in pages:
            self.assertIn('lang="en"',page)
            self.assertNotRegex(page,r'(?i)<(?:script|form|iframe|object|embed)\b')
            self.assertNotRegex(page,r'(?i)(?:src|href)\s*=\s*["\']https?://')
            self.assertNotRegex(page,r'[А-Яа-яЁё]')

    def test_public_site_preserved_on_update_and_rotated_explicitly(self):
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            index=root/"sites"/"sub.example.com"/"index.html"
            with patch.object(m,"ROOT",root):
                m.write_public_subscription_page("sub.example.com")
                before=index.read_text()
                m.write_public_subscription_page("sub.example.com")
                self.assertEqual(index.read_text(),before)
                m.write_public_subscription_page("sub.example.com",replace=True)
                self.assertNotEqual(index.read_text(),before)
                self.assertIn(index.read_text(),m.PUBLIC_SUBSCRIPTION_TEMPLATES)

class StableReleaseTests(unittest.TestCase):
    def test_pinned_release_not_latest(self):
        import io,json,tempfile
        from unittest.mock import patch
        tag="wpo-app-"+"a"*40
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            runtime=root/"runtime"
            runtime.mkdir()
            binary=runtime/tag
            binary.write_bytes(b"test")
            release={"tag_name":tag,"assets":[]}
            with patch.object(m,"ROOT",root),patch.dict(m.os.environ,{"WPO_RELEASE_TAG":tag}),patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(json.dumps(release).encode())) as fetch:
                self.assertEqual(m.download_app(),binary)
                self.assertTrue(fetch.call_args.args[0].full_url.endswith("/releases/tags/"+tag))

    def test_pinned_release_mismatch_rejected(self):
        import io,json
        from unittest.mock import patch
        with patch.dict(m.os.environ,{"WPO_RELEASE_TAG":"wpo-app-"+"a"*40}),patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(json.dumps({"tag_name":"wpo-app-"+"b"*40,"assets":[]}).encode())):
            with self.assertRaisesRegex(RuntimeError,"не соответствует"):
                m.download_app()


class ReleasePreparationTests(unittest.TestCase):
    def test_initial_happ_matches_cascade(self):
        import json,base64,re
        settings=m.initial_happ_settings()
        self.assertIs(settings["subHappAutoDetect"],True)
        self.assertEqual(settings["subProfileMode"],"builtin")
        self.assertIs(settings["subEnableRouting"],True)
        self.assertEqual(settings["subRoutingRules"],settings["subJsonRoutingRules"])
        profile=json.loads(base64.b64decode(settings["subRoutingRules"].removeprefix("happ://routing/onadd/")))
        go=(m.SOURCE/"internal/web/service/cascade_rufin.go").read_text()
        self.assertEqual(profile,json.loads(re.search(r'const cascadeRUFINBase = `([^`]+)`',go).group(1)))
        frontend=(m.SOURCE/"frontend/src/pages/settings/happPresets.ts").read_text().split("case 'ru-fin':",1)[1].split("case 'china-direct':",1)[0]
        for field in ("DirectSites","DirectIp"):
            self.assertEqual(profile[field],json.loads(re.search(field+r': (\[[^\]]+\])',frontend).group(1)))
        entry=(m.SOURCE/"internal/web/cascade/config.go").read_text()
        server=json.loads("["+re.search(r'domains:=\[\]string\{([^}]+)\}',entry).group(1)+"]")
        self.assertEqual(set(server),set(profile["DirectSites"])-{"geosite:private"})
        self.assertLess(len(settings["subRoutingRules"]),8192)
        self.assertEqual(len(profile["DirectSites"]),len(set(profile["DirectSites"])))
    def test_backup_keeps_active_binary_and_data(self):
        import tarfile
        accept=m.backup_filter({"services":{"node":{"volumes":["/opt/wpo/runtime/active:/app/x-ui:ro"]}}})
        for name in ("wpo/runtime/active","wpo/node/database.db","wpo/compose.json"):
            self.assertIsNotNone(accept(tarfile.TarInfo(name)))
        self.assertIsNone(accept(tarfile.TarInfo("wpo/runtime/obsolete")))
    def test_backup_restarts_services_before_compression(self):
        import tempfile,json
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"wpo"
            root.mkdir()
            (root/"state.json").write_text("{}")
            (root/"compose.json").write_text(json.dumps({"services":{}}))
            # The ordering is part of the backup contract; runtime data must
            # be copied before restart, compressed afterwards.
            import inspect
            source=inspect.getsource(m.backup)
            self.assertLess(source.index('compose("stop")'),source.index('archive.add('))
            self.assertLess(source.index('archive.add('),source.index('compose("up"'))
            self.assertLess(source.index('compose("up"'),source.index('gzip.GzipFile'))


class SapphireSubscriptionProxyTests(unittest.TestCase):
    def test_legacy_templates_are_retained_but_not_activated(self):
        import tempfile
        import subprocess
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch.object(m,"ROOT",root):
                m.write_subscription_landing("sub.example.com")
            target=root/"sites"/"sub.example.com"
            classic=target/"wpo-sub-classic.js"
            crystal=target/"wpo-sub-crystal.js"
            old=classic.read_text()
            new=crystal.read_text()
            marker="(() => {\n const data=window.__SUB_PAGE_DATA__"
            self.assertIn(marker,old)
            self.assertTrue(new.startswith(old.split(marker,1)[0]))
            self.assertEqual(new.count(marker),1)
            active=new.split(marker,1)[1]
            for label in ("Копировать ссылку","QR-код","Открыть в Happ","Скачать приложение","Информация о подписке","happ://add/","qrImage(url.href)"):
                self.assertIn(label,active)
            for label in ("Hiddify","Clash / Mihomo","Получено","Отправлено","config-list"):
                self.assertNotIn(label,active)
            self.assertIn("grid-template-columns:minmax(0,1fr)",active)
            for label in ("Мои устройства","deviceSummary","device-count","copyButton.classList.add('copied')"):
                self.assertIn(label,active)
            for label in ("WPO PREMIUM ©","Обновить данные","Техническая поддержка","set('feedback'","ПЕРСОНАЛЬНЫЙ ДОСТУП","<header>","set('status'"):
                self.assertNotIn(label,active)
            import shutil
            if shutil.which("node"):
                for path in (classic,crystal):
                    subprocess.run(["node","--check",str(path)],check=True,capture_output=True)
            self.assertEqual((target/"wpo-sub.js").read_text(), "/* Sapphire is rendered by the embedded application. */\n")
            proxy=m.subscription_proxy()
            self.assertNotIn("sub_filter",proxy)
            self.assertNotIn("wpo-sub.js",proxy)
            self.assertIn("Profile-Title",proxy)
            config=m.nginx_config("panel.example.com","node.example.com","sub.example.com")
            self.assertNotIn('src="/wpo-sub.js',config)
            self.assertNotIn('href="/wpo-sub.css',config)
            self.assertIn("location /assets/",config)


class FinalInstallerTests(unittest.TestCase):
    def test_fresh_node_downloads_overlap_dependency_install(self):
        from unittest.mock import patch
        from threading import Event
        downloads=Event()
        finished=Event()
        binary=Path("/tmp/wpo-app")
        def dependencies():
            self.assertTrue(downloads.wait(3),"WPO download was blocked by dependency installation")
            finished.set()
        def runtime(ready):
            downloads.set()
            ready.result(timeout=3)
        def cert(*args):
            self.assertTrue(finished.is_set(),"ACME started before dependencies were installed")
        with patch.object(m,"ThreadingHTTPServer"), patch.object(m,"Thread"), \
             patch.object(m,"ensure_nginx_image"), patch.object(m,"build_image",side_effect=runtime), \
             patch.object(m,"require_app",return_value=binary), patch.object(m,"issue_certificate",side_effect=cert):
            self.assertEqual(m.prepare_components(["node.example.com"],"admin@example.com",dependency_job=dependencies),binary)

    def test_missing_docker_does_not_block_archive_download(self):
        from unittest.mock import Mock, patch
        ready=Mock()
        ready.done.return_value=False
        with patch.object(m.shutil,"which",return_value=None), patch.object(m,"run") as run:
            self.assertFalse(m.local_image_present("nginx:1.28-alpine",ready))
            run.assert_not_called()

    def test_panel_parallel_preparation_issues_all_certificates_and_waits_for_sites(self):
        from unittest.mock import patch, call
        binary=Path("/tmp/wpo-app")
        with patch.object(m,"ThreadingHTTPServer") as server, patch.object(m,"Thread"), patch.object(m,"ensure_nginx_image") as nginx, patch.object(m,"build_image") as image, patch.object(m,"require_app",return_value=binary) as app, patch.object(m,"issue_certificate") as cert, patch.object(m,"prepare_install_sites") as site:
            domains=["panel.example.com","node.example.com","sub.example.com"]
            self.assertEqual(m.prepare_components(domains,"admin@example.com",site_job=site),binary)
            cert.assert_has_calls([call(d,"admin@example.com",i,3) for i,d in enumerate(domains,1)])
            site.assert_called_once()
            nginx.assert_called_once()
            image.assert_called_once()
            app.assert_called_once()
            server.return_value.__enter__.return_value.shutdown.assert_called_once()

    def test_failed_certificate_does_not_report_preparation_success(self):
        from unittest.mock import patch
        with patch.object(m,"ThreadingHTTPServer") as server, patch.object(m,"Thread"), patch.object(m,"ensure_nginx_image"), patch.object(m,"build_image"), patch.object(m,"require_app"), patch.object(m,"issue_certificate",side_effect=RuntimeError("ACME failed")):
            with self.assertRaisesRegex(RuntimeError,"ACME failed"):
                m.prepare_components(["node.example.com"],"admin@example.com")
            server.return_value.__enter__.return_value.shutdown.assert_called_once()

    def test_resume_before_site_download_finishes(self):
        from unittest.mock import patch
        import tempfile,json
        with tempfile.TemporaryDirectory() as d, patch.object(m,"ROOT",Path(d)):
            domains=["panel.example.com","node.example.com","sub.example.com"]
            (Path(d)/"install-stage").write_text("Выпуск сертификатов ACME")
            (Path(d)/"compose.json").write_text(json.dumps(m.compose_config(*domains,False)))
            self.assertTrue(m.resumable_build(*domains,domains))

    def test_node_site_requires_exact_content(self):
        from unittest.mock import patch
        import tempfile,io
        with tempfile.TemporaryDirectory() as d, patch.object(m,"ROOT",Path(d)):
            path=Path(d)/"sites/node.example.com/index.html"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"expected")
            with patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(b"wrong")):
                with self.assertRaisesRegex(RuntimeError,"другой сайт"):
                    m.verify_node_site("node.example.com")
            with patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(b"expected")):
                m.verify_node_site("node.example.com")

class FinalRegistrationTests(unittest.TestCase):
    def pair(self,node_id=None, populated=True):
        import json
        rows=[]
        for protocol,tag,name,stream in (
            ("vless","in-443-tcp","VLESS Reality",{"network":"tcp","security":"reality"}),
            ("hysteria","in-443-udp","Hysteria 2",{"network":"hysteria","security":"tls","hysteriaSettings":{"version":2}})):
            row={"protocol":protocol,"tag":(f"n{node_id}-" if node_id else "")+tag,"remark":name,
                 "port":443,"enable":True,"streamSettings":json.dumps(stream),
                 "settings":json.dumps({"clients":[{"email":"user","id":"uuid","auth":"auth","subId":"sub"}] if populated else []})}
            if node_id: row["nodeId"]=node_id
            rows.append(row)
        return rows

    def test_exact_profiles_and_user_keys(self):
        pair=m.standard_profiles(self.pair(2),2)
        self.assertEqual(m.profile_members(pair["vless"]),{"user":("uuid","sub")})
        self.assertEqual(m.profile_members(pair["hysteria"]),{"user":("auth","sub")})
        with self.assertRaises(RuntimeError): m.standard_profiles(self.pair(2)[:1],2)
        with self.assertRaises(RuntimeError): m.standard_profiles(self.pair(2)+self.pair(2),2)

    def test_live_api_objects_and_legacy_strings(self):
        import json
        rows=self.pair(2)
        expected=m.standard_profiles(rows,2)
        expected={k:m.profile_members(r) for k,r in expected.items()}
        for row in rows:
            for field in ("settings","streamSettings"):
                row[field]=json.loads(row[field])
        actual=m.standard_profiles(rows,2)
        self.assertEqual({k:m.profile_members(r) for k,r in actual.items()},expected)
        with self.assertRaises(ValueError): m.api_object([])

    def test_waits_until_remote_membership_arrives(self):
        from unittest.mock import patch
        node="msk.example.com"
        ready=[{"id":2,"address":node,"enable":True,"status":"online","configDirty":False}]
        expected={k:m.profile_members(r) for k,r in m.standard_profiles(self.pair(2),2).items()}
        responses=[ready,self.pair(2),self.pair(populated=False),ready,self.pair(2),self.pair(),{"xray":{"state":"running"}}]
        with patch.object(m,"api",side_effect=responses) as api, patch.object(m.time,"sleep") as sleep:
            m.verify_registration("https://panel.example.com","panel",node,"node",2,expected,attempts=2)
            sleep.assert_called_once_with(2)
            self.assertEqual(api.call_count,7)

    def test_empty_both_sides_is_not_success_when_users_expected(self):
        from unittest.mock import patch
        node="msk.example.com"
        ready=[{"id":2,"address":node,"enable":True,"status":"online","configDirty":False}]
        expected={k:m.profile_members(r) for k,r in m.standard_profiles(self.pair(2),2).items()}
        with patch.object(m,"api",side_effect=[ready,self.pair(2,False),self.pair(populated=False)]):
            with self.assertRaisesRegex(RuntimeError,"Не подтверждена готовность"):
                m.verify_registration("https://panel.example.com","panel",node,"node",2,expected,attempts=1)

class SubscriptionProxyBufferTests(unittest.TestCase):
    def test_expanded_subscription_header_buffer(self):
        conf=m.nginx_config("panel.example.com","node.example.com","sub.example.com")
        for directive in ("proxy_buffer_size 32k;","proxy_buffers 8 32k;","proxy_busy_buffers_size 64k;"):
            self.assertEqual(conf.count(directive),1)
            self.assertIn(directive,conf.split("server { listen 80",1)[0])
    def test_reload_uses_fresh_mount_only_when_needed(self):
        from unittest.mock import patch, call
        with patch.object(m,"compose",side_effect=["old","","","new","",""]) as compose:
            m.reload_nginx_config("new")
            self.assertIn(call("run","--rm","--no-deps","-T","nginx","nginx","-t"),compose.call_args_list)
            self.assertIn(call("up","-d","--pull","never","--no-deps","--force-recreate","nginx"),compose.call_args_list)
        with patch.object(m,"compose",side_effect=["new","",""]) as compose:
            m.reload_nginx_config("new")
            self.assertEqual(compose.call_count,3)
