from PIL import Image,ImageDraw
for size in (192,512):
 im=Image.new("RGB",(1000,1000),"#10b981")
 draw=ImageDraw.Draw(im)
 color="#052e25"
 for points in [[(240,340),(500,710),(760,340)],[(500,240),(500,680)]]:
  draw.line(points,fill=color,width=110)
  for x,y in points:draw.ellipse((x-55,y-55,x+55,y+55),fill=color)
 im.resize((size,size),Image.Resampling.LANCZOS).save(f"frontend/public/{size}.png")
