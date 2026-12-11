import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from patch_locales import annotate,annotate_dynamic,annotate_cascade_script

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
    def test_cascade_ternaries_and_errors(self):
        src="label.textContent=ok?'Цепочка применена.':'Ошибка каскада.';const value='direct';throw new Error('Не удалось проверить цепочку.');"
        result,done,missing=annotate_cascade_script(src)
        self.assertIn("nativeCascadeRuntime.applied",result)
        self.assertIn("nativeCascadeRuntime.cascadeError",result)
        self.assertIn("nativeCascadeRuntime.checkFailed",result)
        self.assertIn("const value='direct'",result)
        self.assertEqual(len(done),3)
        self.assertFalse(missing)
    def test_explicit_option_value_stays_russian_when_label_is_localized(self):
        for label in ("Загружаем версии…","Сначала загрузите список","VLESS Reality · порт 443"):
            src="<option>"+label+"</option>"
            result,done,missing=annotate(src)
            self.assertIn('value="'+label+'"',result)
            self.assertIn("data-wpo-msg=",result)
            self.assertIn(label,done)
            self.assertFalse(missing)
if __name__=="__main__":unittest.main()
