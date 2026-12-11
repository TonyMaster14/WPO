import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from patch_locales import annotate,annotate_dynamic

class Locales(unittest.TestCase):
    def test_only_source_owned_labels(self):
        src='<h1>Подключения</h1><input placeholder="Пароль" value="Пароль"><p>{username}</p><option>Клиенты</option><option value="users">Клиенты</option>'
        output,done,missing=annotate(src)
        self.assertIn('<h1 data-wpo-msg=menu.inbounds>Подключения</h1>',output)
        self.assertIn('value="Пароль" data-wpo-placeholder=password',output)
        self.assertIn('<p>{username}</p>',output)
        self.assertIn('<option>Клиенты</option>',output)
        self.assertIn('<option value="users" data-wpo-msg=menu.clients>Клиенты</option>',output)
        self.assertIn("Клиенты",missing)
    def test_unknown_text_remains_visible_and_is_reported(self):
        source='<button>Незнакомая надпись</button>'
        self.assertEqual(annotate(source),(source,set(),{"Незнакомая надпись"}))
    def test_dynamic_literal_only(self):
        src="label.textContent='Клиенты';input.value='Клиенты';other.textContent=user.name;warning.textContent='Неизвестная ошибка'"
        text,done,missing=annotate_dynamic(src)
        self.assertIn("globalThis.wpoNativeText?.('menu.clients','Клиенты')",text)
        self.assertIn("input.value='Клиенты'",text)
        self.assertIn("other.textContent=user.name",text)
        self.assertIn("Неизвестная ошибка",missing)
        self.assertIn("Клиенты",done)
if __name__=="__main__":unittest.main()
