import io,os,pikepdf,shutil
from PIL import Image, ImageOps
from pikepdf import Name, Dictionary
P=["/home/j/openclaw-workspaces/print/media/inbound/openclaw-staged-faa699a1-a48d-47e8-bf41-81c5faf26414/input-99f63208-5dd5-410d-8ef6-cdfebd3d89b5.jpg",
   "/home/j/openclaw-workspaces/print/media/inbound/openclaw-staged-cd580075-b8c9-4611-ac9c-4db5d4224e3e/input-ba8c7653-b169-4690-a894-4870316135f8.jpg"]
for p in P: print(os.path.exists(p), Image.open(p).size)
out="/home/j/openclaw-workspaces/print/out/20261202_Always-with-Me_2页_A4.pdf"
A4W,A4H=595.28,841.89; M=14
pdf=pikepdf.new()
for src in P:
    im=ImageOps.autocontrast(Image.open(src).convert("L"),cutoff=1); w,h=im.size
    s=min((A4W-2*M)/w,(A4H-2*M)/h); pw,ph=w*s,h*s
    buf=io.BytesIO(); im.save(buf,"JPEG",quality=93,optimize=True)
    page=pdf.add_blank_page(page_size=(A4W,A4H))
    st=pdf.make_stream(buf.getvalue()); st.Type=Name.XObject; st.Subtype=Name.Image
    st.Width=w; st.Height=h; st.BitsPerComponent=8; st.ColorSpace=Name.DeviceGray; st.Filter=Name.DCTDecode
    page.Resources=Dictionary(XObject=Dictionary(Im0=st))
    page.Contents=pdf.make_stream(("q %.4f 0 0 %.4f %.4f %.4f cm /Im0 Do Q"%(pw,ph,(A4W-pw)/2,A4H-M-ph)).encode())
    print(w,h,round(s,3))
pdf.docinfo["/Title"]="Always with Me 2页"
pdf.save(out); print("saved",os.path.getsize(out))
import pypdfium2 as pdfium
d=pdfium.PdfDocument(out); print("pages",len(d))
d[0].render(scale=1.0).to_pil().convert("RGB").resize((660,933)).save("/home/j/openclaw-workspaces/print/awm_p1.png")
d[1].render(scale=1.0).to_pil().convert("RGB").resize((660,933)).save("/home/j/openclaw-workspaces/print/awm_p2.png")
shutil.copy2(P[0],"/home/j/openclaw-workspaces/print/scores/files/20261202_AlwaysWithMe_第1页.jpg")
print("ok")
