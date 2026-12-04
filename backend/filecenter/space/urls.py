# -*- coding: utf-8 -*-
"""归档子域路由。"""
from django.urls import path

from filecenter.space import views


urlpatterns = [
    # 归档批次台账（哪些批次已归档、在哪、成功没）
    path("space/batches/", views.ArchiveBatchListView.as_view()),
    # 手动触发批次归档（幂等）
    path(
        "space/batches/<str:batch_key>/archive/",
        views.ArchiveBatchView.as_view(),
    ),
    # 从归档包取回单个文件
    path("space/files/<uuid:uuid>/retrieve/", views.RetrieveFileView.as_view()),
    # 租户用量统计
    path("space/usage/", views.SpaceUsageView.as_view()),
    # 磁盘校准（顺带暴露孤儿文件）
    path("space/calibrate/", views.SpaceCalibrateView.as_view()),
]