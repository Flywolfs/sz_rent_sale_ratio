import re
import cv2

from rapidocr_paddle import RapidOCR

# 注意这里的参数
engine = RapidOCR(det_use_cuda=True, cls_use_cuda=True, rec_use_cuda=True)

image_path = "/home/zhangchi/Documents/shenzhen_rent_sale_ratio/data/run2/screenshots/debug_万托家园_03_community_page.png"
result, elapse_list = engine(image_path)
print(result)
