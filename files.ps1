# Create pages folder
New-Item -ItemType Directory -Force -Path "static/css/pages"

# Create common CSS files
$cssFiles = @(
    "src/static/css/tokens.css",
    "src/static/css/base.css",
    "src/static/css/navbar.css",
    "src/static/css/footer.css"
)

# Create page-specific CSS files
$pageFiles = @(
    "home.css",
    "auth.css",
    "user-dashboard.css",
    "user-profile.css",
    "user-booking.css",
    "user-tracking.css",
    "user-history.css",
    "user-feedback.css",
    "admin-dashboard.css",
    "admin-stations.css",
    "admin-slots.css",
    "admin-feedback.css",
    "admin-profile.css",
    "admin-history.css",
    "admin-analysis.css"
)

foreach ($file in $cssFiles) {
    New-Item -ItemType File -Force -Path $file | Out-Null
}

foreach ($file in $pageFiles) {
    New-Item -ItemType File -Force -Path "static/css/pages/$file" | Out-Null
}

Write-Host "CSS folder structure created successfully!" -ForegroundColor Green