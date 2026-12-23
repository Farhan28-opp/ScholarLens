from pathlib import Path
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from textwrap import wrap
root=Path(__file__).resolve().parent.parent/'static'
for key, title, method, result, limitation in [
 ('a','Synthetic Study A: Low-power sensor networks','We tested 100 simulated sensors in an indoor network. A fixed routing baseline and adaptive routing were evaluated with the same traffic load.','Adaptive routing achieved 92% packet delivery, compared with 81% for fixed routing. Energy consumption decreased by 12%.','The experiment used an indoor simulation only. Outdoor deployment and long-term battery performance remain untested.'),
 ('b','Synthetic Study B: Outdoor sensor networks','We tested 100 simulated sensors in an outdoor network with intermittent interference. Fixed routing and adaptive routing used identical traffic loads.','Adaptive routing achieved 75% packet delivery, compared with 80% for fixed routing. Energy consumption increased by 5%.','The experiment used simulated interference only. Real-world weather conditions and long-term battery performance remain untested.')]:
 c=canvas.Canvas(str(root/f'sample-{key}.pdf'),pagesize=letter)
 for page, entries in enumerate([[('Objective','This synthetic example examines whether adaptive routing improves sensor network reliability and energy efficiency.'),('Methodology',method)],[('Results',result),('Conclusion','The results suggest that routing performance depends on the operating environment.'),('Limitations',limitation)]],1):
  c.setFont('Helvetica-Bold',15);c.drawString(55,738,title);c.setFont('Helvetica',10);c.drawString(55,710,'DEMONSTRATION ONLY - fictional study, not a real publication');y=660
  for heading,text in entries:
   c.setFont('Helvetica-Bold',13);c.drawString(55,y,heading);y-=23;c.setFont('Helvetica',12)
   for line in wrap(text,82):c.drawString(55,y,line);y-=18
   y-=30
  c.setFont('Helvetica',10);c.drawString(55,40,f'Physical PDF page {page}');c.showPage()
 c.save()
