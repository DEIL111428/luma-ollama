"""Document functions for Luma. No macros or formula evaluation."""
import csv
import excel_tools as excel
from review import Preview
from io import BytesIO, StringIO
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from zipfile import ZipFile

EXT = (".docx", ".xlsx", ".pdf")
LIMIT = 16*1024*1024


def checked(raw, ext):
    if len(raw)>LIMIT:
        raise ValueError("Файл больше 16 МиБ.")
    if ext != ".pdf":
        with ZipFile(BytesIO(raw)) as z:
            if len(z.filelist)>2500 or sum(f.file_size for f in z.filelist)>64*1024*1024:
                raise ValueError("Слишком большой архив Office.")
            if any(n.lower().endswith("vbaproject.bin") for n in z.namelist()):
                raise ValueError("Макросы не поддерживаются.")
    return BytesIO(raw)


def load(path):
    if path.stat().st_size>LIMIT: raise ValueError("Файл больше 16 МиБ.")
    return path.read_bytes()


def paragraphs(doc):
    yield from doc.paragraphs
    for table in doc.tables:
        seen=set()
        for row in table.rows:
            for cell in row.cells:
                if cell._tc not in seen:
                    seen.add(cell._tc)
                    yield from cell.paragraphs


def sheet_and_address(book, address):
    name, _, ref=address.rpartition("!")
    sheet=book[name.strip("'")] if name else book.active
    return sheet, ref.upper().strip()


def read(path, part=""):
    ext=path.suffix.lower()
    src=checked(load(path),ext)
    if ext==".xlsx":
        import openpyxl as xl
        from openpyxl.utils import range_boundaries, get_column_letter
        book=xl.load_workbook(src,read_only=True,data_only=False,keep_links=False)
        try:
            sheet,ref=sheet_and_address(book,part or "A1:H12")
            if not re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}(:[A-Z]{1,3}[1-9]\d{0,6})?",ref):
                raise ValueError("Задайте диапазон вида A1:C10.")
            a,b,c,d=range_boundaries(ref)
            if not (a<=c<=16384 and b<=d<=1048576 and (c-a+1)*(d-b+1)<=200):
                raise ValueError("Диапазон должен содержать до 200 ячеек.")
            lines=["Листы: "+", ".join(book.sheetnames),sheet.title+"!"+ref]
            for i,row in enumerate(sheet.iter_rows(min_row=b,max_row=d,min_col=a,max_col=c,values_only=True),b):
                lines.append(" | ".join(f"{get_column_letter(j)}{i}={v}" for j,v in enumerate(row,a) if v is not None))
            text="\n".join(lines)
        finally: book.close()
    elif ext==".docx":
        from docx import Document
        text="\n".join(p.text for p in paragraphs(Document(src)))
    else:
        from pypdf import PdfReader
        pdf=PdfReader(src)
        if pdf.is_encrypted: raise ValueError("PDF защищён паролем.")
        num=int(part or 1)
        if not 1<=num<=len(pdf.pages): raise ValueError("Страницы нет в PDF.")
        value=pdf.pages[num-1].extract_text().strip()
        text=f"Страница {num} из {len(pdf.pages)}\n"+(value or "Нет текстового слоя. Нужен OCR.")
    if ext==".docx" and part:
        start=(int(part)-1)*1000
        if start<0 or start>=len(text): raise ValueError("Фрагмент не найден.")
        text=text[start:]
    return text[:1000]+(" … [фрагмент]" if len(text)>1000 else "")


def pdf_bytes(text):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate,Paragraph
    from xml.sax.saxutils import escape
    fonts=Path(os.environ["SystemRoot"])/"Fonts"
    for n,f in [("LumaRegular","arial.ttf"),("LumaBold","arialbd.ttf")]:
        if n not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(n,str(fonts/f)))
    out=BytesIO()
    doc=SimpleDocTemplate(out,pagesize=A4,leftMargin=54,rightMargin=54,topMargin=60,bottomMargin=60)
    title=ParagraphStyle("Title",fontName="LumaBold",fontSize=19,leading=24,textColor="#135653",spaceAfter=18)
    body=ParagraphStyle("Body",fontName="LumaRegular",fontSize=11,leading=16,spaceAfter=8)
    doc.build([Paragraph(escape(line),title if i==0 and len(line)<90 else body)
               for i,line in enumerate(text.splitlines()) if line.strip()])
    return out.getvalue()


def cell_value(cell,value):
    if len(value)>32767: raise ValueError("Слишком длинное значение.")
    if re.fullmatch(r"-?(?:0|[1-9]\d{0,13})(?:\.\d{1,12})?",value):
        cell.value=float(value) if "." in value else int(value)
    else:
        cell.value=value
        cell.data_type="s"


def build(ext, raw, old, content):
    out=BytesIO()
    src=checked(raw,ext) if raw is not None else None
    preview=content
    details={}
    if ext==".docx":
        from docx import Document
        from docx.shared import Pt,RGBColor
        doc=Document(src)
        if src and old:
            hits=[p for p in paragraphs(doc) if old in p.text]
            if len(hits)!=1 or hits[0].text.count(old)!=1:
                raise ValueError("Нужно одно совпадение в пределах абзаца.")
            runs=[r for r in hits[0].runs if old in r.text]
            if len(runs)!=1 or any(runs[0]._r.xpath(q) for q in (".//w:drawing",".//w:fldChar",".//w:instrText")):
                raise ValueError("Фрагмент пересекает границу форматирования. Выберите более короткий текст.")
            details=dict(before=hits[0].text,after=hits[0].text.replace(old,content,1),location=next(i for i,p in enumerate(paragraphs(doc),1) if p._p is hits[0]._p))
            runs[0].text=runs[0].text.replace(old,content,1)
            preview=f"Было\n{old}\n\nСтанет\n{content}"
        else:
            if not src:
                doc.styles["Normal"].font.name="Calibri"
                doc.styles["Normal"].font.size=Pt(11)
            for i,line in enumerate(content.splitlines()):
                if not src and i==0 and len(line)<90:
                    h=doc.add_heading(line,0)
                    h.runs[0].font.color.rgb=RGBColor.from_string("135653")
                else: doc.add_paragraph(line)
            if src: preview="Добавление в конец\n"+content
        doc.save(out)
    elif ext==".xlsx":
        import openpyxl as xl
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
        book=xl.load_workbook(src) if src else xl.Workbook()
        if src:
            sheet,addr=excel.locate(book,old,single=True)
            if not re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,6}",addr): raise ValueError("Укажите ячейку, например B2.")
            cell=sheet[addr]
            if cell.column>16384 or sheet.protection.sheet: raise ValueError("Ячейка недоступна.")
            preview=f"{sheet.title}!{addr}\nБыло: {cell.value if cell.value is not None else 'пусто'}\nСтанет: {content}"
            previous=cell.value
            if cell.data_type=="f": raise ValueError("Ячейка содержит формулу. Выберите ячейку с исходным значением.")
            parsed=excel.amount(content)
            if isinstance(previous,(int,float)) and parsed is not None:
                content=format(parsed,"f")
            cell_value(cell,content)
            if previous==cell.value:raise ValueError("Значение не изменилось.")
            context=sheet.cell(cell.row,1).value if cell.column!=1 else None
            field=sheet.cell(1,cell.column).value if cell.row>1 else None
            rubles="₽" in cell.number_format or (str(field).lower()=="сумма" and str(sheet["A1"].value).lower()=="категория")
            details=dict(sheet=sheet.title,address=addr,rows=[[previous,cell.value]],category=context,field=field,rubles=rubles)
        else:
            sheet=book.active
            sheet.title="Данные"
            sep=next((x for x in ("\t",";","|",",") if x in content.splitlines()[0]),";")
            rows=list(csv.reader(StringIO(content),delimiter=sep))
            if len(rows)>500 or max(map(len,rows))>40: raise ValueError("Максимум 500 строк и 40 столбцов.")
            for i,row in enumerate(rows,1):
                for j,v in enumerate(row,1):
                    cell=sheet.cell(i,j)
                    cell_value(cell,v.strip())
                    if i==1:
                        cell.font=Font(name="Calibri",size=11,color="FFFFFF",bold=True)
                        cell.fill=PatternFill("solid",fgColor="135653")
                    col=sheet.column_dimensions[get_column_letter(j)]
                    col.width=min(65,max(col.width,len(v)+4))
            details=dict(sheet=sheet.title,rows=list(sheet.values))
            sheet.freeze_panes="A2"
            sheet.row_dimensions[1].height=22
            sheet.auto_filter.ref=sheet.dimensions
            if excel.style_new(sheet):
                details["rows"]=list(sheet.values)
                details["summary"]="Денежный формат ₽ · чередование строк · автоматический итог"
        book.save(out)
        book.close()
    else:
        addition=pdf_bytes(content)
        from pypdf import PdfReader,PdfWriter
        generated=PdfReader(BytesIO(addition))
        details=dict(pages=[page.extract_text() for page in generated.pages],offset=0)
        if not src: return addition,Preview(preview,**details)
        if old: raise ValueError("В PDF можно только добавлять страницы. Оставьте old пустым.")
        reader=PdfReader(src)
        details["offset"]=len(reader.pages)
        if reader.is_encrypted: raise ValueError("Защищённый PDF.")
        if b"/ByteRange" in raw: raise ValueError("Подписанный PDF не изменяется.")
        writer=PdfWriter(clone_from=reader)
        writer.append(generated)
        writer.write(out)
        preview="Новые страницы в конце PDF\n"+content
    return out.getvalue(),Preview(preview,**details)


def save(path,backups,ask,recheck,content,old=None):
    if not content.strip() or len(content)>30000: raise ValueError("Требуется текст до 30 000 символов.")
    create=old is None
    if create and path.exists(): raise FileExistsError("Файл уже существует. Выберите другое имя.")
    raw=None if create else load(path)
    ext=path.suffix.lower()
    result,preview=build(ext,raw,old,content)
    return publish(path,backups,ask,recheck,raw,result,preview)


def publish(path,backups,ask,recheck,raw,result,preview):
    create=raw is None
    ext=path.suffix.lower()
    checked(result,ext)
    notice="Новый документ в notes" if create else "Перед правкой сохранится копия. Сложное оформление может измениться."
    title=("Создать файл " if create else "Изменить файл ")+ext[1:].upper()
    if ext==".xlsx" and not create:
        title="Изменить ячейку Excel" if preview.details.get("address") else "Добавить диаграмму" if preview.details.get("chart") else "Оформить таблицу Excel"
    ask(title,str(path),preview,notice)
    recheck()
    if create:
        with path.open("xb") as f: f.write(result)
        return "Документ создан"
    if load(path)!=raw: raise ValueError("Документ изменён во время просмотра.")
    backups.mkdir(parents=True,exist_ok=True)
    backup=backups/(uuid4().hex[:12]+"-"+path.name)
    with backup.open("xb") as f: f.write(raw)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        temp=Path(f.name)
    try:
        temp.write_bytes(result)
        recheck()
        if load(path)!=raw: raise ValueError("Документ изменён во время записи.")
        os.replace(temp,path)
    finally: temp.unlink(missing_ok=True)
    detail=preview.details if isinstance(preview,Preview) else {}
    change=detail.get("summary","Документ обновлён")
    if "address" in detail:
        before,after=detail["rows"][0]
        change=f"{detail['sheet']}!{detail['address']} · {before} → {after}"
    return change+". Копия: "+backup.name

