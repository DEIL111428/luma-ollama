from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import actions
import desktop_tools as desktop


class OfficeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.backups=self.root/"backup"

    def run_tool(self,tool,**args):
        return actions.execute(tool,args,self.root,self.backups,lambda *_:True,lambda *_:None)

    def verify_change(self,filename,content,old,new,part=""):
        self.run_tool("create_file",filename=filename,content=content)
        path=self.root/filename
        before=path.read_bytes()
        self.run_tool("edit_file",filename=filename,old=old,new=new)
        self.assertEqual(next(self.backups.iterdir()).read_bytes(),before)
        self.assertIn(new,self.run_tool("document",filename=filename,part=part))

    def test_docx(self):
        self.verify_change("Файл.docx","План проекта\nЭтап первый","первый","второй")
        self.assertIn("План проекта",self.run_tool("document",filename="Файл.docx",part="1"))

    def test_xlsx(self):
        self.verify_change("План.xlsx","Этап;Срок\nПроверка;3","Данные!B2","17","A1:B2")
        self.assertIn("B2=17",self.run_tool("document",filename="План.xlsx",part="B2"))
        self.run_tool("edit_file",filename="План.xlsx",old="A2",new="=1+1")
        from openpyxl import load_workbook
        wb=load_workbook(self.root/"План.xlsx")
        self.assertEqual(wb.active["A2"].data_type,"s")
        self.assertEqual(wb.active["B2"].data_type,"n")
        wb.close()

    def test_pdf(self):
        self.verify_change("Тест.pdf","Тест кириллицы\nДокумент","","Страница два","2")
        self.assertIn("Тест кириллицы",self.run_tool("document",filename="Тест.pdf",part="1"))

    def test_links(self):
        for url in ["file:///a","javascript:alert(1)","https://user@a.com","http://python.org","https://127.0.0.1","https://a.com\\@b.ru"]:
            with self.assertRaises(ValueError): desktop.https_url(url)
        with patch("os.startfile") as op:
            self.run_tool("open_site",url="www.python.org")
            op.assert_called_once_with("https://www.python.org")

    def test_cancel(self):
        with patch("os.startfile") as op:
            with self.assertRaises(actions.Declined):
                actions.execute("open_site",{"url":"python.org"},self.root,self.backups,None,None)
            op.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_tool("window",app="other",operation="close")

if __name__=="__main__":
    unittest.main()

