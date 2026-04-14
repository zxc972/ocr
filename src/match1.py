# match1.py — main OCR pipeline (YOLO label-det + perspective correct + PP-OCRv5)
#
# The CTC monkey-patches attach per-char bounding-boxes and per-char top-K
# probabilities to each OCR line. Downstream consumers use these to run the
# self-supervised intra-image glyph disambiguation.

import os
import cv2
import json
import numpy as np

# CTC monkey-patches MUST be imported BEFORE paddleocr so the patches are
# installed on the paddlex CTCLabelDecode class before the pipeline uses it.
try:
    import ctc_char_boxes as _ctc_char_boxes_patch    # per-char bbox patch
except Exception as _err_cb:
    _ctc_char_boxes_patch = None
    print(f"[match1] ctc_char_boxes 未启用: {_err_cb}")

try:
    import ctc_rerecog as _ctc_topk_patch             # per-char top-K patch
except Exception as _err_tk:
    _ctc_topk_patch = None
    print(f"[match1] ctc_rerecog 未启用: {_err_tk}")

from paddleocr import PaddleOCR

# Re-apply patches after paddleocr loads paddlex fully.
for _patch in (_ctc_char_boxes_patch, _ctc_topk_patch):
    if _patch is not None:
        try:
            _patch.ensure_patched()
        except Exception as _e:
            print(f"[match1] ensure_patched 失败(忽略): {_e}")

from ultralytics import YOLO
import traceback
import tempfile
import shutil
import uuid
from PIL import Image

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))


class OrientationCorrector:
    """图像方向矫正器"""

    def __init__(self):
        self.model = None
        self._load_model()

    def _load_model(self):
        """加载方向分类模型"""
        try:
            from paddleocr import DocImgOrientationClassification
            # 模型常驻内存
            self.model = DocImgOrientationClassification(model_name="PP-LCNet_x1_0_doc_ori")
            print("方向矫正模型加载成功")
        except Exception as e:
            print(f"方向矫正模型加载失败: {str(e)}")
            self.model = None

    def correct_orientation(self, image_path, temp_dir=None):
        """矫正图像方向，返回矫正后的图像路径和旋转角度"""
        if self.model is None:
            return image_path, 0

        try:
            # 预测图片方向
            output = self.model.predict(image_path, batch_size=1)
            direction = output[0]['label_names'][0]

            if direction == '0':
                return image_path, 0

            # 打开原始图片
            img = Image.open(image_path)

            # 根据方向标签进行旋转修正
            if direction == '90':
                corrected_img = img.transpose(Image.ROTATE_90)
                rotation_angle = 90
            elif direction == '180':
                corrected_img = img.transpose(Image.ROTATE_180)
                rotation_angle = 180
            elif direction == '270':
                corrected_img = img.transpose(Image.ROTATE_270)
                rotation_angle = 270
            else:
                corrected_img = img
                rotation_angle = 0

            # 如果提供了临时目录，保存到临时目录
            if temp_dir and os.path.exists(temp_dir):
                # 生成唯一文件名
                original_name = os.path.basename(image_path)
                name_parts = os.path.splitext(original_name)
                corrected_filename = f"{name_parts[0]}_oriented{name_parts[1]}"
                corrected_path = os.path.join(temp_dir, corrected_filename)
            else:
                # 如果没有提供临时目录，创建一个临时文件（调用方需自行清理）
                fallback_dir = tempfile.mkdtemp(prefix="orient_fallback_")
                corrected_path = os.path.join(fallback_dir, "corrected.jpg")

            # 保存矫正后的图像
            corrected_img.save(corrected_path)
            return corrected_path, rotation_angle

        except Exception as e:
            print(f"方向矫正失败: {str(e)}")
            return image_path, 0


class XiangtieInformationExtractor:
    def __init__(self, enable_orientation_correction=True):
        print("正在初始化算法模型 (全局常驻)...")
        # 1. 加载 YOLO 模型 (常驻)
        self.model_path = os.path.join(CURRENT_DIR, "offline_models", "yolo", "best.pt")
        self.model = YOLO(self.model_path)

        # 2. 初始化方向矫正器 (常驻)
        self.enable_orientation_correction = enable_orientation_correction
        self.orientation_corrector = OrientationCorrector() if enable_orientation_correction else None

        # 3. 初始化 OCR 模型 (常驻)
        self.ocr_model = None
        self._init_ocr_model()

        print("所有模型初始化完成，服务就绪。")

    def _init_ocr_model(self):
        """初始化OCR模型"""
        if self.ocr_model is None:
            try:
                print("正在加载 PaddleOCR 模型...")
                self.ocr_model = PaddleOCR(
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    text_detection_model_name="PP-OCRv5_server_det",
                    text_recognition_model_name="PP-OCRv5_server_rec",
                    return_word_box=True,
                    device="gpu",
                    cpu_threads=10
                )
                print("OCR模型加载成功")
            except Exception as e:
                print(f"OCR模型初始化失败: {str(e)}")
                traceback.print_exc()

    def apply_orientation_correction(self, image_path, temp_dir=None):
        """应用方向矫正，使用临时目录保存矫正后的图像"""
        if not self.enable_orientation_correction or self.orientation_corrector is None:
            oriented_image = cv2.imread(image_path)
            return image_path, oriented_image, 0

        try:
            # 传入临时目录给方向矫正器
            oriented_image_path, rotation_angle = self.orientation_corrector.correct_orientation(
                image_path, temp_dir=temp_dir
            )

            # 读取矫正后的图像
            oriented_image = cv2.imread(oriented_image_path)

            # 如果矫正后的图像路径不等于原始路径（说明创建了临时文件）
            # 并且这个临时文件在临时目录中，我们稍后会统一清理
            return oriented_image_path, oriented_image, rotation_angle

        except Exception as e:
            print(f"方向矫正失败: {str(e)}")
            # 如果方向矫正失败，仍然返回原始图像
            oriented_image = cv2.imread(image_path)
            return image_path, oriented_image, 0

    def load_annotation(self, annotation_path):
        with open(annotation_path, 'r', encoding='utf-8') as f:
            annotation = json.load(f)
        return annotation

    def find_label_corners(self, mask, image_shape=None, yolo_bbox=None):
        # 膨胀掩码，防止边缘文字被裁切（按掩码尺寸自适应核大小，3%）
        h_mask, w_mask = mask.shape[:2]
        kernel_size = max(int(min(h_mask, w_mask) * 0.03), 5)
        if kernel_size % 2 == 0:
            kernel_size += 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        mask = cv2.dilate(mask, kernel, iterations=1)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None, None

        largest_contour = max(contours, key=cv2.contourArea)
        epsilon = 0.01 * cv2.arcLength(largest_contour, True)
        approx = cv2.approxPolyDP(largest_contour, epsilon, True)

        if len(approx) == 4:
            corners = self._order_corners(approx.reshape(4, 2))
        else:
            corners = self._get_min_area_rect_corners(largest_contour)

        return corners, largest_contour

    def _order_corners(self, corners):
        center = np.mean(corners, axis=0)
        vectors = corners - center
        angles = np.arctan2(vectors[:, 1], vectors[:, 0])
        sorted_indices = np.argsort(angles)
        sorted_corners = corners[sorted_indices]
        return sorted_corners.astype(np.float32)

    def _get_min_area_rect_corners(self, contour):
        rect = cv2.minAreaRect(contour)
        box = cv2.boxPoints(rect)
        return self._order_corners(box)

    def auto_detect_output_size(self, corners):
        distances = []
        for i in range(4):
            p1 = corners[i]
            p2 = corners[(i + 1) % 4]
            distance = np.linalg.norm(p2 - p1)
            distances.append(distance)
        width = int((distances[0] + distances[2]) / 2)
        height = int((distances[1] + distances[3]) / 2)
        return (max(width, 100), max(height, 100))

    def perspective_correct(self, image, corners, output_size=None, padding=20):
        if output_size is None:
            output_size = self.auto_detect_output_size(corners)
        width, height = output_size

        dst_points = np.array([
            [padding, padding],
            [width - 1 + padding, padding],
            [width - 1 + padding, height - 1 + padding],
            [padding, height - 1 + padding]
        ], dtype=np.float32)

        padded_size = (width + 2 * padding, height + 2 * padding)
        matrix = cv2.getPerspectiveTransform(corners, dst_points)
        corrected = cv2.warpPerspective(image, matrix, padded_size)
        return corrected, matrix

    def perform_ocr_on_image(self, image, temp_dir):
        """Run OCR on a standardized image. Returns a list of dicts with
        text, score, polygon, bbox_width, bbox_height, and (when the CTC
        monkey-patches are active) char_texts, char_polys, per_char_topk.
        """
        if self.ocr_model is None:
            self._init_ocr_model()
            if self.ocr_model is None:
                return []

        temp_path = None
        try:
            # 使用传入的临时目录
            if temp_dir and os.path.exists(temp_dir):
                temp_path = os.path.join(temp_dir, f"temp_ocr_{uuid.uuid4().hex}.jpg")
                cv2.imwrite(temp_path, image)
            else:
                # 保底机制，如果不传目录
                fd, temp_path = tempfile.mkstemp(suffix=".jpg")
                os.close(fd)
                cv2.imwrite(temp_path, image)

            # 调用 OCR
            result = self.ocr_model.predict(temp_path)

            # 立即清理图片
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except:
                    pass

            ocr_results = []
            for res in result:
                # Per-line per-char info (populated by ctc_char_boxes patch
                # when return_word_box=True).
                text_word = None
                text_word_region = None
                try:
                    text_word = res['text_word']
                except Exception:
                    text_word = None
                try:
                    text_word_region = res['text_word_region']
                except Exception:
                    text_word_region = None

                for idx, (text, score, poly) in enumerate(
                        zip(res['rec_texts'], res['rec_scores'], res['rec_polys'])):
                    poly_array = np.array(poly)
                    x_coords = poly_array[:, 0]
                    y_coords = poly_array[:, 1]
                    bbox_width = np.max(x_coords) - np.min(x_coords)
                    bbox_height = np.max(y_coords) - np.min(y_coords)

                    # char-level info (one entry per *character* after patch)
                    char_texts = None
                    char_polys = None
                    try:
                        if text_word is not None and idx < len(text_word):
                            ct = text_word[idx]
                            # element type: either list of chars or list of words
                            char_texts = list(ct) if ct is not None else None
                        if text_word_region is not None and idx < len(text_word_region):
                            cp_raw = text_word_region[idx]
                            char_polys = [
                                [list(pt) for pt in box]
                                for box in (cp_raw or [])
                            ]
                    except Exception:
                        char_texts, char_polys = None, None

                    item = {
                        "text": text,
                        "score": float(score),
                        "polygon": poly.tolist(),
                        "bbox_width": float(bbox_width),
                        "bbox_height": float(bbox_height),
                    }
                    if char_texts is not None and char_polys is not None \
                            and len(char_texts) == len(char_polys) \
                            and len(char_texts) > 0:
                        item["char_texts"] = char_texts
                        item["char_polys"] = char_polys
                    # Snapshot per-char top-K (attribute injected by the
                    # ctc_rerecog monkey-patch on the text string object).
                    _pctk = getattr(text, "per_char_topk", None)
                    if _pctk is not None:
                        item["per_char_topk"] = _pctk
                    ocr_results.append(item)

            # Character-level disambiguation is NOT done here. Callers who
            # want it import intra_image_glyph.apply_intra_image_glyph_disambiguation
            # and run it on the returned ocr_results (which already carry the
            # per_char_topk and char_polys needed).
            return ocr_results

        except Exception as e:
            print(f"OCR处理失败: {str(e)}")
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except:
                    pass
            return []

    def calculate_relative_coordinates(self, ocr_results, standard_image):
        h, w = standard_image.shape[:2]
        center_x, center_y = w // 2, h // 2

        results_with_coords = []
        for result in ocr_results:
            polygon = result['polygon']
            poly_array = np.array(polygon)
            text_center_x = np.mean(poly_array[:, 0])
            text_center_y = np.mean(poly_array[:, 1])

            relative_x = text_center_x - center_x
            relative_y = text_center_y - center_y

            new_item = {
                "text": result['text'],
                "confidence": result['score'],
                "relative_coordinates": {
                    "x": float(relative_x),
                    "y": float(relative_y)
                },
                "absolute_coordinates": {
                    "center_x": float(text_center_x),
                    "center_y": float(text_center_y),
                    "image_center_x": float(center_x),
                    "image_center_y": float(center_y)
                },
                "polygon": polygon,
                "bbox_width": result['bbox_width'],
                "bbox_height": result['bbox_height']
            }
            # Preserve per-char fields that downstream disambiguators depend on.
            for _k in ("per_char_topk", "char_polys", "char_texts",
                       "original_text", "disambiguated",
                       "disambiguation_source", "rerank_swaps"):
                if _k in result:
                    new_item[_k] = result[_k]
            # Additional belt-and-braces: the text object itself may carry
            # per_char_topk as an attribute (_TopKStr from ctc_rerecog). If
            # the dict key is absent but the attribute is present, lift it.
            if "per_char_topk" not in new_item:
                _tk = getattr(result.get("text"), "per_char_topk", None)
                if _tk is not None:
                    new_item["per_char_topk"] = _tk
            results_with_coords.append(new_item)
        return results_with_coords

    def generate_template(self, sample_image_path, annotation_path, output_dir):
        """ 
        从样本箱贴图像生成模板
        :param output_dir: 必须传入本次请求的临时目录
        :return: template_data 字典
        """
        print("正在生成模板...")

        # 确保输出目录存在
        if not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)

        annotation = self.load_annotation(annotation_path)
        original_annotations = annotation.get("annotations", [])

        # 【重要修改】传入临时目录给方向矫正
        oriented_image_path, oriented_image, rotation_angle = self.apply_orientation_correction(
            sample_image_path, temp_dir=output_dir
        )

        # 如果方向矫正失败，使用原始图像
        if oriented_image is None:
            print("方向矫正失败，使用原始图像")
            oriented_image = cv2.imread(sample_image_path)
            oriented_image_path = sample_image_path

        original_image_size = (oriented_image.shape[1], oriented_image.shape[0])

        results = self.model.predict(
            source=oriented_image_path,
            conf=0.25,
            imgsz=640,
            retina_masks=True,
            save=False
        )

        perspective_matrix = None
        standard_image = None
        standard_image_size = None

        for r in results:
            if r.masks is not None and len(r.masks) > 0:
                mask = r.masks.data[0].cpu().numpy()
                mask = (mask > 0).astype(np.uint8) * 255
                if mask.shape[:2] != oriented_image.shape[:2]:
                    mask = cv2.resize(mask, (oriented_image.shape[1], oriented_image.shape[0]))

                # 提取 YOLO bbox 作为最小扩展基准
                bbox = None
                if r.boxes is not None and len(r.boxes) > 0:
                    bbox = r.boxes.xyxy[0].cpu().numpy().astype(float)

                corners, _ = self.find_label_corners(mask, image_shape=oriented_image.shape, yolo_bbox=bbox)
                if corners is not None:
                    standard_image, perspective_matrix = self.perspective_correct(oriented_image, corners)
                    standard_image_size = (standard_image.shape[1], standard_image.shape[0])
                    break

        if perspective_matrix is not None and standard_image is not None:
            template_data = {
                "original_image": sample_image_path,
                "oriented_image": oriented_image_path,
                "rotation_angle": rotation_angle,
                "standard_image_size": list(standard_image_size),
                "anchor_point": [standard_image_size[0] // 2, standard_image_size[1] // 2],
                "fields": {}
            }

            for ann in original_annotations:
                field_type = ann["类别"]
                coord_info = ann["坐标信息"]
                original_coords = (
                    float(coord_info["中心X"]),
                    float(coord_info["中心Y"]),
                    float(coord_info["宽度"]),
                    float(coord_info["高度"])
                )
                standard_coords = self.transform_coordinates_to_standard(
                    original_coords, perspective_matrix, original_image_size, standard_image_size
                )
                template_data["fields"][field_type] = {
                    "识别内容": ann["识别内容"],
                    "坐标信息": standard_coords
                }

            # 保存模板文件到指定的临时目录
            template_output_path = os.path.join(output_dir, "template.json")
            with open(template_output_path, 'w', encoding='utf-8') as f:
                json.dump(template_data, f, ensure_ascii=False, indent=2)

            return template_data
        else:
            print("错误：无法完成图像矫正")
            return None

    def transform_coordinates_to_standard(self, original_coords, perspective_matrix, original_image_size,
                                          standard_image_size):
        center_x, center_y, width, height = original_coords
        x1 = center_x - width / 2
        y1 = center_y - height / 2
        x2 = center_x + width / 2
        y2 = center_y + height / 2

        points = np.array([
            [x1, y1, 1],
            [x2, y1, 1],
            [x2, y2, 1],
            [x1, y2, 1]
        ], dtype=np.float32).T

        transformed_points = perspective_matrix @ points
        w_coords = transformed_points[2]
        w_coords = np.where(np.abs(w_coords) < 1e-10, 1e-10, w_coords)
        transformed_points = transformed_points / w_coords

        transformed_x = transformed_points[0]
        transformed_y = transformed_points[1]

        min_x = np.min(transformed_x)
        max_x = np.max(transformed_x)
        min_y = np.min(transformed_y)
        max_y = np.max(transformed_y)

        new_center_x = (min_x + max_x) / 2
        new_center_y = (min_y + max_y) / 2
        new_width = max_x - min_x
        new_height = max_y - min_y

        anchor_x = standard_image_size[0] / 2
        anchor_y = standard_image_size[1] / 2
        relative_center_x = new_center_x - anchor_x
        relative_center_y = new_center_y - anchor_y

        return {
            "center_x": float(relative_center_x),
            "center_y": float(relative_center_y),
            "width": float(new_width),
            "height": float(new_height)
        }

    def process_target_image(self, target_image_path, temp_dir):
        """ 
        处理目标箱贴图像
        :param temp_dir: 必须传入本次请求的临时目录，用于OCR临时文件
        """
        # 【重要修改】传入临时目录给方向矫正
        oriented_image_path, oriented_image, rotation_angle = self.apply_orientation_correction(
            target_image_path, temp_dir=temp_dir
        )

        # 如果方向矫正失败，使用原始图像
        if oriented_image is None:
            print(f"方向矫正失败，使用原始图像: {target_image_path}")
            oriented_image = cv2.imread(target_image_path)
            oriented_image_path = target_image_path

        results = self.model.predict(
            source=oriented_image_path,
            conf=0.25,
            imgsz=640,
            retina_masks=True,
            save=False
        )

        standard_image = None
        ocr_results = []

        for r in results:
            if r.masks is not None and len(r.masks) > 0:
                mask = r.masks.data[0].cpu().numpy()
                mask = (mask > 0).astype(np.uint8) * 255
                if mask.shape[:2] != oriented_image.shape[:2]:
                    mask = cv2.resize(mask, (oriented_image.shape[1], oriented_image.shape[0]))

                bbox = None
                if r.boxes is not None and len(r.boxes) > 0:
                    bbox = r.boxes.xyxy[0].cpu().numpy().astype(float)

                corners, _ = self.find_label_corners(mask, image_shape=oriented_image.shape, yolo_bbox=bbox)
                if corners is not None:
                    standard_image, perspective_matrix = self.perspective_correct(oriented_image, corners)

                    if standard_image is not None:
                        try:
                            # 传递 temp_dir 给 OCR
                            ocr_results = self.perform_ocr_on_image(standard_image, temp_dir=temp_dir)
                            ocr_results_with_coords = self.calculate_relative_coordinates(ocr_results, standard_image)
                            return standard_image, ocr_results_with_coords
                        except Exception as e:
                            print(f"OCR处理过程中发生错误: {str(e)}")
                            return None, []
                else:
                    return None, []
            else:
                return None, []

        return None, []

    def normalize_coordinates_for_matching(self, coords, image_size):
        width, height = image_size
        normalized_coords = {
            "center_x": (coords["center_x"] + width / 2) / width,
            "center_y": (coords["center_y"] + height / 2) / height,
            "width": coords["width"] / width,
            "height": coords["height"] / height
        }
        return normalized_coords

    def match_fields_with_template(self, ocr_results_with_coords, standard_image, template_data):
        """ 
        字段匹配
        :param template_data: 必须作为参数传入，不要使用 self.template_data
        """
        if template_data is None:
            return {}, {}

        if not ocr_results_with_coords:
            extraction_result = {field_type: "" for field_type in template_data["fields"].keys()}
            return extraction_result, {}

        extraction_result = {}
        match_details = {}

        standard_image_size = (standard_image.shape[1], standard_image.shape[0])
        template_image_size = tuple(template_data["standard_image_size"])

        for field_type, field_info in template_data["fields"].items():
            template_coords = field_info["坐标信息"]
            normalized_template_coords = self.normalize_coordinates_for_matching(
                template_coords, template_image_size
            )

            best_match = None
            best_combined_distance = float('inf')

            for ocr_item in ocr_results_with_coords:
                ocr_coords = ocr_item["relative_coordinates"]
                normalized_ocr_coords = self.normalize_coordinates_for_matching(
                    {
                        "center_x": ocr_coords["x"],
                        "center_y": ocr_coords["y"],
                        "width": ocr_item["bbox_width"],
                        "height": ocr_item["bbox_height"]
                    }, standard_image_size
                )

                position_distance = np.sqrt(
                    (normalized_ocr_coords["center_x"] - normalized_template_coords["center_x"]) ** 2 +
                    (normalized_ocr_coords["center_y"] - normalized_template_coords["center_y"]) ** 2
                )

                size_similarity = abs(normalized_ocr_coords["width"] - normalized_template_coords["width"]) + \
                                  abs(normalized_ocr_coords["height"] - normalized_template_coords["height"])

                combined_distance = position_distance * 0.7 + size_similarity * 0.3

                if combined_distance < best_combined_distance:
                    best_combined_distance = combined_distance
                    best_match = ocr_item

            distance_threshold = 0.2
            if best_match and best_combined_distance < distance_threshold:
                extraction_result[field_type] = best_match["text"]
                match_details[field_type] = {
                    "matched_text": best_match["text"],
                    "confidence": best_match["confidence"],
                    "distance": best_combined_distance,
                    "position": best_match["absolute_coordinates"]
                }
            else:
                extraction_result[field_type] = ""

        return extraction_result, match_details

    def extract_information(self, sample_image_path, annotation_path, target_images):
        """ 信息抽取主函数 """

        # 【关键修复】每次请求创建一个独立的临时目录
        # 这个变量是局部变量，每次请求都是全新的，不会被下一次请求污染
        current_temp_dir = tempfile.mkdtemp(prefix="xiangtie_req_")
        print(f"本次请求临时目录: {current_temp_dir}")

        try:
            if not os.path.exists(sample_image_path):
                raise FileNotFoundError(f"样本图像文件不存在: {sample_image_path}")
            if not os.path.exists(annotation_path):
                raise FileNotFoundError(f"标注文件不存在: {annotation_path}")

            if isinstance(target_images, str):
                if os.path.isfile(target_images):
                    target_image_list = [target_images]
                elif os.path.isdir(target_images):
                    image_extensions = ['.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif']
                    target_image_list = []
                    for file in os.listdir(target_images):
                        if any(file.lower().endswith(ext) for ext in image_extensions):
                            target_image_list.append(os.path.join(target_images, file))
                else:
                    raise ValueError(f"目标图像路径无效: {target_images}")
            elif isinstance(target_images, list):
                target_image_list = [f for f in target_images if os.path.isfile(f)]
            else:
                raise ValueError("target_images 参数必须是字符串路径或路径列表")

            if not target_image_list:
                raise ValueError("未找到有效的目标图像文件")

            # 【关键修复】生成模板，传入 current_temp_dir
            # 并获取返回的 template_data 数据，绝不存入 self.template_data
            template_data = self.generate_template(sample_image_path, annotation_path, output_dir=current_temp_dir)
            if not template_data:
                raise RuntimeError("模板生成失败")

            results = {}
            for i, target_image_path in enumerate(target_image_list):
                print(f"处理进度: {i + 1}/{len(target_image_list)} - {os.path.basename(target_image_path)}")
                if not os.path.exists(target_image_path):
                    results[target_image_path] = {"error": "文件不存在"}
                    continue

                try:
                    # 传入 temp_dir
                    standard_image, ocr_results = self.process_target_image(target_image_path,
                                                                            temp_dir=current_temp_dir)
                    if standard_image is not None and ocr_results:
                        # 传入 template_data
                        extraction_result, match_details = self.match_fields_with_template(ocr_results, standard_image,
                                                                                           template_data)
                        results[target_image_path] = extraction_result
                    else:
                        results[target_image_path] = {"error": "图像处理失败"}
                except Exception as e:
                    print(f"处理图像 {target_image_path} 时发生错误: {str(e)}")
                    results[target_image_path] = {"error": f"处理失败: {str(e)}"}

            print(f"成功处理 {len([r for r in results.values() if 'error' not in r])}/{len(target_image_list)} 张图像")
            return results

        finally:
            # 只清理本次请求的临时目录
            if current_temp_dir and os.path.exists(current_temp_dir):
                try:
                    shutil.rmtree(current_temp_dir)
                    print(f"已清理本次请求临时目录: {current_temp_dir}")
                except Exception as e:
                    print(f"清理临时目录失败: {str(e)}")