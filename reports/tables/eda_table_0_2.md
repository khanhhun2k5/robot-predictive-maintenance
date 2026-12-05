**Bảng 0.2 – Danh mục truy vấn SQL**

| Tệp                      | Truy vấn                                                                                                                                                                                               |
|:-------------------------|:-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 00_settings.sql          | settings                                                                                                                                                                                               |
| 01_build_tables.sql      | raw_samples, samples, conditions, condition_failures, samples_enriched, drop_raw_view                                                                                                                  |
| 10_data_quality.sql      | completeness, validity_by_motor, quality_rules_summary, uniqueness, sampling_interval, gaps, motor_alignment, label_consistency, referential_integrity, constant_series, issue_heatmap, spike_examples |
| 20_distribution.sql      | label_balance, histogram, moments_by_motor, pareto_failures_by_session_motor, pareto_failures_by_motor, failure_episodes, values_sample                                                                |
| 30_descriptive_stats.sql | descriptive_excel_style, stats_by_motor_label, stats_by_operating_mode, session_summary                                                                                                                |
| 40_correlation.sql       | pearson_pairs, spearman_pairs, point_biserial, contingency, eta_squared, scatter_sample, cross_motor_temperature                                                                                       |
| 50_trend_seasonality.sql | resampled, resampled_all, rolling, linear_trend, autocorrelation, failure_onset, by_session_date, sessions_by_length                                                                                   |
