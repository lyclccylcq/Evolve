# Extract the Android vector and pixel definitions without including the Java sources in the app.
require 'json'
root = File.expand_path('../../app/src/main', __dir__)
ui = File.join(root, 'java/com/example/evolve/ui')
gear = {}
Dir.glob(File.join(root, 'res/drawable/eq_*.xml')).sort.each do |file|
  gear[File.basename(file, '.xml').delete_prefix('eq_')] =
    File.read(file).scan(/<path [^>]*>/).map do |tag|
      { data: tag[/pathData="([^"]+)"/, 1], stroke: tag.include?('strokeWidth') }
    end
end
badges = {}
File.read(File.join(ui, 'Honor.java')).scan(/([A-Z]+)\(\s+((?:"[.+#]{12}",?\s*){12})\)/) do |name, rows|
  badges[name] = rows.scan(/[.+#]{12}/)
end
raise 'missing badge' unless badges.size == 9
layers = []
section = ''
File.foreach(File.join(ui, 'TrainingArtView.java')) do |line|
  section = 'upper' if line.include?('private void upperBody')
  section = 'lower' if line.include?('private void lowerBody')
  section = 'back' if line.include?('if (back)')
  section = 'glutes' if line.include?('if (glutes)')
  section = 'front' if section == 'back' && line.include?('} else {')
  section = 'legs' if section == 'glutes' && line.include?('} else {')
  section = 'upper' if section == 'front' && line.strip == '}'
  section = 'lower' if section == 'legs' && line.strip == '}'
  if line =~ /region\((.*?), (\d+), "(.*?)"\);/
    condition, opacity, data = $1, $2.to_i, $3
    layers << { section: section, focus: condition.downcase.gsub('focus == trainingfocus.', '').split(' || '),
                opacity: opacity, data: data, stroke: false }
  elsif line =~ /line\((\d+), "(.*?)"\);/
    layers << { section: section, focus: [], opacity: $1.to_i, data: $2, stroke: true }
  end
end
raise 'missing vector' unless gear.size == 49 && layers.size >= 20
# Normalize empty arrays across macOS JSON gem versions.
art = JSON.pretty_generate({ gear: gear, badges: badges, layers: layers }).gsub(/\[\n\s*\]/, '[]')
File.write(File.join(__dir__, '../Evolve/Artwork.json'), art + "\n")
